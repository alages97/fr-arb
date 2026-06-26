import itertools
import math
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from decimal import Decimal
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

from .clients import (
    FetchError,
    canonical_symbol,
    fetch_hyperliquid_candles,
    fetch_hyperliquid_dex,
    fetch_hyperliquid_perp_dex_names,
    fetch_variational,
)
from .models import FundingQuote


@dataclass
class PairSource:
    symbol: str
    coin: str
    exchange: str
    volume_24h_usd: Decimal
    mark_price: Optional[Decimal]


@dataclass
class PairCandidate:
    x_symbol: str
    y_symbol: str
    x_coin: str
    y_coin: str
    direction: str
    hedge_ratio: float
    z_score: float
    correlation: float
    half_life_hours: Optional[float]
    observations: int
    x_price: float
    y_price: float
    x_volume_24h: Decimal
    y_volume_24h: Decimal
    score: float


def decimal_to_float(value: Optional[Decimal]) -> float:
    if value is None:
        return 0.0
    return float(value)


def quote_volume(quote: FundingQuote) -> Decimal:
    return quote.volume_24h_usd or Decimal("0")


def dex_arg_to_name(value: str) -> Optional[str]:
    value = value.strip()
    if value.lower() in ("main", "default"):
        return None
    return value


def fetch_hyperliquid_sources(
    dexes: Sequence[str],
    timeout: float,
) -> List[FundingQuote]:
    dex_names: List[Optional[str]] = []
    normalized = [dex.strip() for dex in dexes if dex.strip()]
    if not normalized or "all" in {dex.lower() for dex in normalized}:
        dex_names.append(None)
        dex_names.extend(fetch_hyperliquid_perp_dex_names(timeout=timeout))
    else:
        dex_names = [dex_arg_to_name(dex) for dex in normalized]

    quotes: List[FundingQuote] = []
    errors: List[str] = []
    for dex in dex_names:
        try:
            quotes.extend(fetch_hyperliquid_dex(dex, timeout=timeout))
        except Exception as exc:
            errors.append(f"{dex or 'main'}: {exc}")
    if errors and not quotes:
        raise FetchError("; ".join(errors))
    return quotes


def build_pair_sources(
    hyperliquid_quotes: Iterable[FundingQuote],
    variational_symbols: Iterable[str],
    symbols: Optional[Iterable[str]],
    min_volume_usd: Decimal,
    max_symbols: int,
) -> List[PairSource]:
    variational_set = set(variational_symbols)
    wanted = {canonical_symbol(symbol) for symbol in symbols} if symbols else None
    best: Dict[str, FundingQuote] = {}

    for quote in hyperliquid_quotes:
        if quote.symbol not in variational_set:
            continue
        if wanted is not None and quote.symbol not in wanted:
            continue
        if quote_volume(quote) < min_volume_usd:
            continue
        existing = best.get(quote.symbol)
        if existing is None or quote_volume(quote) > quote_volume(existing):
            best[quote.symbol] = quote

    selected = sorted(best.values(), key=quote_volume, reverse=True)[:max_symbols]
    return [
        PairSource(
            symbol=quote.symbol,
            coin=quote.raw_symbol,
            exchange=quote.exchange,
            volume_24h_usd=quote_volume(quote),
            mark_price=quote.mark_price,
        )
        for quote in selected
    ]


def closes_from_candles(candles: List[Dict[str, object]]) -> Dict[int, float]:
    series: Dict[int, float] = {}
    for candle in candles:
        timestamp = candle.get("t")
        close = candle.get("c")
        if timestamp is None or close is None:
            continue
        try:
            price = float(close)
        except (TypeError, ValueError):
            continue
        if price > 0:
            series[int(timestamp)] = price
    return series


def fetch_close_series(
    sources: Sequence[PairSource],
    interval: str,
    lookback_days: int,
    timeout: float,
    workers: int,
) -> Dict[str, Dict[int, float]]:
    end_ms = int(time.time() * 1000)
    start_ms = end_ms - lookback_days * 24 * 60 * 60 * 1000
    series: Dict[str, Dict[int, float]] = {}
    with ThreadPoolExecutor(max_workers=max(1, workers)) as executor:
        future_to_source = {
            executor.submit(
                fetch_hyperliquid_candles,
                source.coin,
                interval,
                start_ms,
                end_ms,
                timeout,
            ): source
            for source in sources
        }
        for future in as_completed(future_to_source):
            source = future_to_source[future]
            try:
                closes = closes_from_candles(future.result())
            except Exception:
                continue
            if closes:
                series[source.symbol] = closes
    return series


def mean(values: Sequence[float]) -> float:
    return sum(values) / len(values)


def stddev(values: Sequence[float]) -> float:
    if len(values) < 2:
        return 0.0
    m = mean(values)
    variance = sum((value - m) ** 2 for value in values) / (len(values) - 1)
    return math.sqrt(max(variance, 0.0))


def covariance(left: Sequence[float], right: Sequence[float]) -> float:
    if len(left) != len(right) or len(left) < 2:
        return 0.0
    left_mean = mean(left)
    right_mean = mean(right)
    return sum((x - left_mean) * (y - right_mean) for x, y in zip(left, right)) / (
        len(left) - 1
    )


def correlation(left: Sequence[float], right: Sequence[float]) -> float:
    denom = stddev(left) * stddev(right)
    if denom <= 0:
        return 0.0
    return covariance(left, right) / denom


def ols_beta_alpha(x_values: Sequence[float], y_values: Sequence[float]) -> Tuple[float, float]:
    x_var = covariance(x_values, x_values)
    if x_var <= 0:
        return 0.0, mean(y_values)
    beta = covariance(x_values, y_values) / x_var
    alpha = mean(y_values) - beta * mean(x_values)
    return beta, alpha


def half_life_hours(spread: Sequence[float]) -> Optional[float]:
    if len(spread) < 3:
        return None
    lagged = list(spread[:-1])
    current = list(spread[1:])
    lagged_mean = mean(lagged)
    current_mean = mean(current)
    var_lagged = sum((value - lagged_mean) ** 2 for value in lagged)
    if var_lagged <= 0:
        return None
    phi = sum((a - lagged_mean) * (b - current_mean) for a, b in zip(lagged, current)) / var_lagged
    if phi <= 0 or phi >= 1:
        return None
    return -math.log(2) / math.log(phi)


def log_returns(values: Sequence[float]) -> List[float]:
    return [math.log(values[i] / values[i - 1]) for i in range(1, len(values))]


def analyze_pair(
    x: PairSource,
    y: PairSource,
    x_series: Dict[int, float],
    y_series: Dict[int, float],
    min_points: int,
) -> Optional[PairCandidate]:
    timestamps = sorted(set(x_series).intersection(y_series))
    if len(timestamps) < min_points:
        return None

    x_prices = [x_series[timestamp] for timestamp in timestamps]
    y_prices = [y_series[timestamp] for timestamp in timestamps]
    if min(x_prices) <= 0 or min(y_prices) <= 0:
        return None

    x_logs = [math.log(price) for price in x_prices]
    y_logs = [math.log(price) for price in y_prices]
    beta, alpha = ols_beta_alpha(x_logs, y_logs)
    if beta <= 0:
        return None

    spread = [y_log - alpha - beta * x_log for x_log, y_log in zip(x_logs, y_logs)]
    spread_std = stddev(spread)
    if spread_std <= 0:
        return None
    z_score = (spread[-1] - mean(spread)) / spread_std
    corr = correlation(log_returns(x_prices), log_returns(y_prices))
    half_life = half_life_hours(spread)

    if z_score > 0:
        direction = f"long {x.symbol} / short {y.symbol}"
    else:
        direction = f"long {y.symbol} / short {x.symbol}"

    half_life_penalty = 1.0
    if half_life is not None:
        half_life_penalty = 1.0 + max(half_life, 0.0) / 24.0
    score = abs(z_score) * max(corr, 0.0) / half_life_penalty

    return PairCandidate(
        x_symbol=x.symbol,
        y_symbol=y.symbol,
        x_coin=x.coin,
        y_coin=y.coin,
        direction=direction,
        hedge_ratio=beta,
        z_score=z_score,
        correlation=corr,
        half_life_hours=half_life,
        observations=len(timestamps),
        x_price=x_prices[-1],
        y_price=y_prices[-1],
        x_volume_24h=x.volume_24h_usd,
        y_volume_24h=y.volume_24h_usd,
        score=score,
    )


def analyze_pairs(
    dexes: Sequence[str],
    symbols: Optional[Iterable[str]] = None,
    lookback_days: int = 30,
    interval: str = "1h",
    max_symbols: int = 40,
    min_volume_usd: Decimal = Decimal("1000000"),
    min_points: int = 100,
    min_correlation: float = 0.7,
    min_abs_z: float = 1.5,
    max_half_life_hours: Optional[float] = 168.0,
    timeout: float = 15.0,
    workers: int = 8,
    limit: int = 20,
) -> Tuple[List[PairCandidate], List[PairSource]]:
    variational_symbols = {quote.symbol for quote in fetch_variational(timeout=timeout)}
    hyperliquid_quotes = fetch_hyperliquid_sources(dexes=dexes, timeout=timeout)
    sources = build_pair_sources(
        hyperliquid_quotes=hyperliquid_quotes,
        variational_symbols=variational_symbols,
        symbols=symbols,
        min_volume_usd=min_volume_usd,
        max_symbols=max_symbols,
    )
    close_series = fetch_close_series(
        sources=sources,
        interval=interval,
        lookback_days=lookback_days,
        timeout=timeout,
        workers=workers,
    )
    source_by_symbol = {source.symbol: source for source in sources if source.symbol in close_series}

    candidates: List[PairCandidate] = []
    for x_symbol, y_symbol in itertools.combinations(sorted(source_by_symbol), 2):
        candidate = analyze_pair(
            source_by_symbol[x_symbol],
            source_by_symbol[y_symbol],
            close_series[x_symbol],
            close_series[y_symbol],
            min_points=min_points,
        )
        if candidate is None:
            continue
        if candidate.correlation < min_correlation:
            continue
        if abs(candidate.z_score) < min_abs_z:
            continue
        if (
            max_half_life_hours is not None
            and candidate.half_life_hours is not None
            and candidate.half_life_hours > max_half_life_hours
        ):
            continue
        candidates.append(candidate)

    candidates.sort(key=lambda item: item.score, reverse=True)
    return candidates[:limit], list(source_by_symbol.values())
