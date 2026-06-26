import json
import time
import urllib.error
import urllib.request
from decimal import Decimal, InvalidOperation
from typing import Any, Dict, Iterable, List, Optional, Set

from .models import DAYS_PER_YEAR, FundingQuote


VARIATIONAL_STATS_URL = (
    "https://omni-client-api.prod.ap-northeast-1.variational.io/metadata/stats"
)
HYPERLIQUID_INFO_URL = "https://api.hyperliquid.xyz/info"
LIGHTER_BASE_URL = "https://mainnet.zklighter.elliot.ai"

ALIASES = {
    "UBTC": "BTC",
    "UETH": "ETH",
    "GOLD": "XAU",
    "SILVER": "XAG",
    "COPPER": "XCU",
    "OIL": "WTI",
    "USA100": "US100",
    "USA500": "US500",
    "SP500": "US500",
    "USTECH": "US100",
}

LIGHTER_RWA_STRATEGY_INDICES = {3, 4, 5, 6, 7}
STATIC_RWA_SYMBOLS = {
    "XAU",
    "XAG",
    "XCU",
    "XPT",
    "XPD",
    "WTI",
    "NATGAS",
    "BRENTOIL",
    "EURUSD",
    "USDKRW",
    "USDJPY",
    "GBPUSD",
    "USDCHF",
    "NZDUSD",
    "SKHYNIX",
    "SAMSUNG",
    "HYUNDAI",
    "HANMI",
    "KRCOMP",
    "NVDA",
    "TSLA",
    "CRCL",
    "GOOGL",
    "MSTR",
    "MSFT",
    "AMZN",
    "AAPL",
    "COIN",
    "META",
    "INTC",
    "HOOD",
    "ASML",
    "AMD",
    "SNDK",
    "SPY",
    "QQQ",
    "DIA",
    "BOTZ",
    "MAGS",
    "IWM",
}


class FetchError(RuntimeError):
    pass


def canonical_symbol(symbol: Any) -> str:
    text = str(symbol or "").strip().upper()
    if ":" in text:
        text = text.split(":", 1)[1]
    return ALIASES.get(text, text)


def static_asset_class(symbol: Any) -> str:
    return "rwa" if canonical_symbol(symbol) in STATIC_RWA_SYMBOLS else "unknown"


def lighter_asset_class(detail: Dict[str, Any], symbol: Any) -> str:
    strategy_index = detail.get("strategy_index")
    if strategy_index in LIGHTER_RWA_STRATEGY_INDICES:
        return "rwa"
    return static_asset_class(symbol)


def decimal_or_none(value: Any) -> Optional[Decimal]:
    if value is None or value == "":
        return None
    try:
        return Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None


def decimal_or_zero(value: Any) -> Decimal:
    parsed = decimal_or_none(value)
    return parsed if parsed is not None else Decimal("0")


def http_json(
    url: str,
    method: str = "GET",
    body: Optional[Dict[str, Any]] = None,
    timeout: float = 15.0,
) -> Any:
    data = None
    headers = {"User-Agent": "funding-rate-arb/0.1"}
    if body is not None:
        data = json.dumps(body).encode("utf-8")
        headers["Content-Type"] = "application/json"
    request = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return json.loads(response.read().decode("utf-8"))
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
        raise FetchError(f"failed to fetch {url}: {exc}") from exc


def entry_spread_bps_from_prices(bid: Optional[Decimal], ask: Optional[Decimal]) -> Optional[Decimal]:
    if bid is None or ask is None or bid <= 0 or ask <= 0:
        return None
    midpoint = (bid + ask) / Decimal("2")
    if midpoint <= 0:
        return None
    return (ask - bid) / midpoint * Decimal("10000")


def entry_spread_bps_from_quote(quote: Dict[str, Any]) -> Optional[Decimal]:
    for key in ("size_1k", "base", "size_100k"):
        level = quote.get(key) or {}
        bid = decimal_or_none(level.get("bid"))
        ask = decimal_or_none(level.get("ask"))
        spread = entry_spread_bps_from_prices(bid, ask)
        if spread is not None:
            return spread
    return None


def fee_percent_to_bps(value: Any) -> Decimal:
    fee_percent = decimal_or_none(value)
    if fee_percent is None:
        return Decimal("0")
    return fee_percent * Decimal("100")


def fetch_lighter_spread_bps(market_id: Any, timeout: float = 15.0) -> Optional[Decimal]:
    if market_id is None:
        return None
    payload = http_json(
        f"{LIGHTER_BASE_URL}/api/v1/orderBookOrders?market_id={market_id}&limit=1",
        timeout=timeout,
    )
    bids = payload.get("bids") or []
    asks = payload.get("asks") or []
    if not bids or not asks:
        return None
    bid = decimal_or_none(bids[0].get("price"))
    ask = decimal_or_none(asks[0].get("price"))
    return entry_spread_bps_from_prices(bid, ask)


def variational_rate_to_period(
    raw_rate: Decimal,
    interval_hours: Decimal,
    mode: str,
) -> Decimal:
    if mode == "annualized":
        periods_per_year = DAYS_PER_YEAR * Decimal("24") / interval_hours
        return raw_rate / periods_per_year
    if mode == "daily":
        return raw_rate * (interval_hours / Decimal("24"))
    if mode == "interval":
        return raw_rate
    raise ValueError("variational rate mode must be annualized, daily, or interval")


def fetch_variational(mode: str = "annualized", timeout: float = 15.0) -> List[FundingQuote]:
    payload = http_json(VARIATIONAL_STATS_URL, timeout=timeout)
    quotes: List[FundingQuote] = []
    for listing in payload.get("listings", []):
        raw_rate = decimal_or_none(listing.get("funding_rate"))
        interval_s = decimal_or_none(listing.get("funding_interval_s"))
        if raw_rate is None or interval_s is None or interval_s <= 0:
            continue
        interval_hours = interval_s / Decimal("3600")
        open_interest = listing.get("open_interest") or {}
        long_oi = decimal_or_zero(open_interest.get("long_open_interest"))
        short_oi = decimal_or_zero(open_interest.get("short_open_interest"))
        symbol = canonical_symbol(listing.get("ticker"))
        quote_block = listing.get("quotes") or {}
        quotes.append(
            FundingQuote(
                exchange="variational",
                symbol=symbol,
                raw_symbol=str(listing.get("ticker", "")),
                rate_per_period=variational_rate_to_period(raw_rate, interval_hours, mode),
                interval_hours=interval_hours,
                raw_rate=raw_rate,
                raw_rate_mode=mode,
                mark_price=decimal_or_none(listing.get("mark_price")),
                volume_24h_usd=decimal_or_none(listing.get("volume_24h")),
                open_interest_usd=long_oi + short_oi,
                entry_spread_bps=entry_spread_bps_from_quote(quote_block),
                taker_fee_bps=Decimal("0"),
                maker_fee_bps=Decimal("0"),
                asset_class=static_asset_class(symbol),
                updated_at=quote_block.get("updated_at"),
                source=VARIATIONAL_STATS_URL,
            )
        )
    return quotes


def hyperliquid_quote_from_context(
    asset: Dict[str, Any],
    context: Dict[str, Any],
    dex: Optional[str] = None,
) -> Optional[FundingQuote]:
    if asset.get("isDelisted"):
        return None
    raw_rate = decimal_or_none(context.get("funding"))
    if raw_rate is None:
        return None
    raw_symbol = str(asset.get("name", ""))
    symbol = canonical_symbol(raw_symbol)
    mark_price = decimal_or_none(context.get("markPx")) or decimal_or_none(context.get("oraclePx"))
    open_interest_base = decimal_or_none(context.get("openInterest"))
    open_interest_usd = None
    if open_interest_base is not None and mark_price is not None:
        open_interest_usd = open_interest_base * mark_price
    exchange = "hyperliquid" if not dex else f"hyperliquid:{dex}"
    return FundingQuote(
        exchange=exchange,
        symbol=symbol,
        raw_symbol=raw_symbol,
        rate_per_period=raw_rate,
        interval_hours=Decimal("1"),
        raw_rate=raw_rate,
        raw_rate_mode="1h",
        mark_price=mark_price,
        volume_24h_usd=decimal_or_none(context.get("dayNtlVlm")),
        open_interest_usd=open_interest_usd,
        taker_fee_bps=Decimal("0"),
        maker_fee_bps=Decimal("0"),
        asset_class=static_asset_class(symbol),
        source=HYPERLIQUID_INFO_URL,
        metadata={"dex": dex or "main"},
    )


def fetch_hyperliquid_dex(dex: Optional[str], timeout: float = 15.0) -> List[FundingQuote]:
    body: Dict[str, Any] = {"type": "metaAndAssetCtxs"}
    if dex:
        body["dex"] = dex
    payload = http_json(
        HYPERLIQUID_INFO_URL,
        method="POST",
        body=body,
        timeout=timeout,
    )
    if not isinstance(payload, list) or len(payload) < 2:
        raise FetchError("unexpected Hyperliquid metaAndAssetCtxs response")
    meta, asset_contexts = payload[0], payload[1]
    universe = meta.get("universe", [])
    quotes: List[FundingQuote] = []
    for asset, context in zip(universe, asset_contexts):
        quote = hyperliquid_quote_from_context(asset, context, dex=dex)
        if quote is not None:
            quotes.append(quote)
    return quotes


def fetch_hyperliquid_perp_dex_names(timeout: float = 15.0) -> List[str]:
    payload = http_json(
        HYPERLIQUID_INFO_URL,
        method="POST",
        body={"type": "perpDexs"},
        timeout=timeout,
    )
    if not isinstance(payload, list):
        raise FetchError("unexpected Hyperliquid perpDexs response")
    names = []
    for dex in payload:
        if not dex:
            continue
        name = dex.get("name")
        if name:
            names.append(str(name))
    return names


def fetch_hyperliquid_candles(
    coin: str,
    interval: str,
    start_ms: int,
    end_ms: int,
    timeout: float = 15.0,
) -> List[Dict[str, Any]]:
    payload = http_json(
        HYPERLIQUID_INFO_URL,
        method="POST",
        body={
            "type": "candleSnapshot",
            "req": {
                "coin": coin,
                "interval": interval,
                "startTime": start_ms,
                "endTime": end_ms,
            },
        },
        timeout=timeout,
    )
    if payload is None:
        return []
    if not isinstance(payload, list):
        raise FetchError(f"unexpected Hyperliquid candle response for {coin}")
    return payload


def fetch_hyperliquid(
    timeout: float = 15.0,
    include_hip3: bool = True,
    symbols: Optional[Set[str]] = None,
    asset_class_filter: str = "all",
) -> List[FundingQuote]:
    dex_names: List[Optional[str]] = [None]
    if include_hip3:
        dex_names.extend(fetch_hyperliquid_perp_dex_names(timeout=timeout))

    quotes: List[FundingQuote] = []
    errors: List[str] = []
    for dex in dex_names:
        try:
            for quote in fetch_hyperliquid_dex(dex, timeout=timeout):
                if symbols is not None and quote.symbol not in symbols:
                    continue
                if asset_class_filter != "all" and quote.asset_class != asset_class_filter:
                    continue
                quotes.append(quote)
        except Exception as exc:
            dex_name = dex or "main"
            errors.append(f"{dex_name}: {exc}")
    if errors and not quotes:
        raise FetchError("; ".join(errors))
    return quotes


def fetch_lighter(
    timeout: float = 15.0,
    symbols: Optional[Set[str]] = None,
    asset_class_filter: str = "all",
) -> List[FundingQuote]:
    funding_payload = http_json(f"{LIGHTER_BASE_URL}/api/v1/funding-rates", timeout=timeout)
    details_payload = http_json(
        f"{LIGHTER_BASE_URL}/api/v1/orderBookDetails?filter=perp",
        timeout=timeout,
    )
    details_by_market = {
        item.get("market_id"): item
        for item in details_payload.get("order_book_details", [])
        if item.get("market_id") is not None
    }
    quotes: List[FundingQuote] = []
    for row in funding_payload.get("funding_rates", []):
        if str(row.get("exchange", "")).lower() != "lighter":
            continue
        raw_rate = decimal_or_none(row.get("rate"))
        if raw_rate is None:
            continue
        market_id = row.get("market_id")
        detail = details_by_market.get(market_id, {})
        if detail.get("status") not in (None, "active"):
            continue
        symbol = canonical_symbol(row.get("symbol"))
        asset_class = lighter_asset_class(detail, symbol)
        if symbols is not None and symbol not in symbols:
            continue
        if asset_class_filter != "all" and asset_class != asset_class_filter:
            continue
        mark_price = decimal_or_none(detail.get("last_trade_price"))
        open_interest_base = decimal_or_none(detail.get("open_interest"))
        open_interest_usd = None
        if open_interest_base is not None and mark_price is not None:
            open_interest_usd = open_interest_base * mark_price
        spread_bps = None
        if asset_class == "rwa":
            spread_bps = fetch_lighter_spread_bps(market_id, timeout=timeout)
        quotes.append(
            FundingQuote(
                exchange="lighter",
                symbol=symbol,
                raw_symbol=str(row.get("symbol", "")),
                rate_per_period=raw_rate,
                interval_hours=Decimal("8"),
                raw_rate=raw_rate,
                raw_rate_mode="8h",
                mark_price=mark_price,
                volume_24h_usd=decimal_or_none(detail.get("daily_quote_token_volume")),
                open_interest_usd=open_interest_usd,
                entry_spread_bps=spread_bps,
                taker_fee_bps=fee_percent_to_bps(detail.get("taker_fee")),
                maker_fee_bps=fee_percent_to_bps(detail.get("maker_fee")),
                asset_class=asset_class,
                source=f"{LIGHTER_BASE_URL}/api/v1/funding-rates",
                metadata={
                    "market_id": str(market_id),
                    "lighter_strategy_index": str(detail.get("strategy_index")),
                },
            )
        )
    return quotes


def propagate_asset_classes(quotes: Iterable[FundingQuote]) -> None:
    rwa_symbols = {quote.symbol for quote in quotes if quote.asset_class == "rwa"}
    for quote in quotes:
        if quote.symbol in rwa_symbols:
            quote.asset_class = "rwa"


def fetch_all(
    exchanges: Iterable[str],
    variational_rate_mode: str = "annualized",
    timeout: float = 15.0,
    symbols: Optional[Set[str]] = None,
    asset_class_filter: str = "all",
) -> List[FundingQuote]:
    all_quotes: List[FundingQuote] = []
    errors: List[str] = []
    for exchange in exchanges:
        try:
            if exchange == "variational":
                all_quotes.extend(fetch_variational(variational_rate_mode, timeout))
            elif exchange == "hyperliquid":
                all_quotes.extend(
                    fetch_hyperliquid(
                        timeout=timeout,
                        symbols=symbols,
                        asset_class_filter=asset_class_filter,
                    )
                )
            elif exchange == "lighter":
                all_quotes.extend(
                    fetch_lighter(
                        timeout=timeout,
                        symbols=symbols,
                        asset_class_filter=asset_class_filter,
                    )
                )
            else:
                raise ValueError(f"unknown exchange {exchange}")
        except Exception as exc:
            errors.append(f"{exchange}: {exc}")
    if errors and not all_quotes:
        raise FetchError("; ".join(errors))
    if errors:
        now = str(int(time.time()))
        all_quotes.append(
            FundingQuote(
                exchange="errors",
                symbol="",
                raw_symbol="",
                rate_per_period=Decimal("0"),
                interval_hours=Decimal("1"),
                raw_rate=Decimal("0"),
                raw_rate_mode="error",
                updated_at=now,
                metadata={"errors": " | ".join(errors)},
            )
        )
    propagate_asset_classes(all_quotes)
    return all_quotes
