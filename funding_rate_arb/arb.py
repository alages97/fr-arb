from collections import defaultdict
from decimal import Decimal
from typing import Dict, Iterable, List, Optional

from .models import FundingOpportunity, FundingQuote


def quote_passes_filters(
    quote: FundingQuote,
    min_volume_usd: Decimal,
    min_open_interest_usd: Decimal,
    max_entry_spread_bps: Optional[Decimal],
) -> bool:
    if quote.exchange == "errors":
        return False
    if min_volume_usd > 0:
        if quote.volume_24h_usd is None or quote.volume_24h_usd < min_volume_usd:
            return False
    if min_open_interest_usd > 0:
        if quote.open_interest_usd is None or quote.open_interest_usd < min_open_interest_usd:
            return False
    if max_entry_spread_bps is not None and quote.entry_spread_bps is not None:
        if quote.entry_spread_bps > max_entry_spread_bps:
            return False
    return True


def best_by_exchange(quotes: Iterable[FundingQuote]) -> Dict[str, FundingQuote]:
    best: Dict[str, FundingQuote] = {}
    for quote in quotes:
        existing = best.get(quote.exchange)
        if existing is None:
            best[quote.exchange] = quote
            continue
        if quote.volume_24h_usd is not None and existing.volume_24h_usd is not None:
            if quote.volume_24h_usd > existing.volume_24h_usd:
                best[quote.exchange] = quote
    return best


def build_opportunity(
    left: FundingQuote,
    right: FundingQuote,
    notional_usd: Decimal,
    stop_loss_usd: Decimal,
    take_profit_usd: Decimal,
    more_often_threshold_bps: Decimal,
) -> FundingOpportunity:
    if left.rate_per_day <= right.rate_per_day:
        long_leg, short_leg = left, right
    else:
        long_leg, short_leg = right, left
    spread_per_day = short_leg.rate_per_day - long_leg.rate_per_day
    estimated_daily_pnl = notional_usd * spread_per_day
    estimated_yearly_pnl = estimated_daily_pnl * Decimal("365")
    cadence = "daily"
    if spread_per_day * Decimal("10000") >= more_often_threshold_bps:
        cadence = "intraday"
    notes = (
        "Equal USD notional: long the lower funding-rate venue and short the "
        "higher funding-rate venue. Funding-rate signs use the standard perp "
        "convention: positive means longs pay shorts. TP/SL prices use the "
        "current mark as the entry reference and apply the same USD target to "
        "each leg."
    )
    return FundingOpportunity(
        symbol=left.symbol,
        long_leg=long_leg,
        short_leg=short_leg,
        spread_per_day=spread_per_day,
        notional_usd=notional_usd,
        estimated_daily_pnl_usd=estimated_daily_pnl,
        estimated_yearly_pnl_usd=estimated_yearly_pnl,
        stop_loss_usd=stop_loss_usd,
        take_profit_usd=take_profit_usd,
        cadence=cadence,
        notes=notes,
    )


def find_opportunities(
    quotes: Iterable[FundingQuote],
    require_exchange: str = "variational",
    min_daily_bps: Decimal = Decimal("5"),
    notional_usd: Decimal = Decimal("10000"),
    min_volume_usd: Decimal = Decimal("100000"),
    min_open_interest_usd: Decimal = Decimal("50000"),
    max_entry_spread_bps: Optional[Decimal] = Decimal("50"),
    stop_loss_usd: Decimal = Decimal("500"),
    take_profit_usd: Optional[Decimal] = None,
    more_often_threshold_bps: Decimal = Decimal("20"),
    limit: int = 15,
) -> List[FundingOpportunity]:
    if take_profit_usd is None:
        take_profit_usd = stop_loss_usd
    filtered = [
        quote
        for quote in quotes
        if quote_passes_filters(
            quote,
            min_volume_usd=min_volume_usd,
            min_open_interest_usd=min_open_interest_usd,
            max_entry_spread_bps=max_entry_spread_bps,
        )
    ]
    by_symbol: Dict[str, List[FundingQuote]] = defaultdict(list)
    for quote in filtered:
        by_symbol[quote.symbol].append(quote)

    opportunities: List[FundingOpportunity] = []
    for symbol_quotes in by_symbol.values():
        by_exchange = best_by_exchange(symbol_quotes)
        required = by_exchange.get(require_exchange)
        if required is None:
            continue
        for exchange, quote in by_exchange.items():
            if exchange == require_exchange:
                continue
            opportunity = build_opportunity(
                required,
                quote,
                notional_usd=notional_usd,
                stop_loss_usd=stop_loss_usd,
                take_profit_usd=take_profit_usd,
                more_often_threshold_bps=more_often_threshold_bps,
            )
            if opportunity.spread_bps_per_day >= min_daily_bps:
                opportunities.append(opportunity)

    opportunities.sort(
        key=lambda item: (item.spread_per_day, item.estimated_daily_pnl_usd),
        reverse=True,
    )
    return opportunities[:limit]
