import json
from decimal import Decimal
from typing import Iterable, List

from .models import FundingOpportunity, FundingQuote


def fmt_decimal(value: Decimal, places: int = 4) -> str:
    quant = Decimal("1").scaleb(-places)
    return f"{value.quantize(quant):,f}"


def fmt_optional_decimal(value: Decimal, places: int = 2) -> str:
    if value is None:
        return "-"
    return fmt_decimal(value, places)


def fmt_usd_optional(value: Decimal, places: int = 2) -> str:
    if value is None:
        return "-"
    return f"${fmt_decimal(value, places)}"


def fmt_price(value: Decimal) -> str:
    if value is None:
        return "-"
    if abs(value) >= Decimal("100"):
        return fmt_decimal(value, 2)
    if abs(value) >= Decimal("1"):
        return fmt_decimal(value, 4)
    return fmt_decimal(value, 6)


def pct(value: Decimal, places: int = 2) -> str:
    return f"{fmt_decimal(value * Decimal('100'), places)}%"


def bps(value: Decimal, places: int = 2) -> str:
    return fmt_decimal(value * Decimal("10000"), places)


def funding_pct(value: Decimal, places: int = 4) -> str:
    return f"{fmt_decimal(value * Decimal('100'), places)}%"


def quote_label(quote: FundingQuote) -> str:
    return f"{quote.exchange}:{quote.symbol}"


def table(rows: List[List[str]], headers: List[str]) -> str:
    widths = [len(header) for header in headers]
    for row in rows:
        for index, cell in enumerate(row):
            widths[index] = max(widths[index], len(cell))
    rendered = []
    rendered.append("  ".join(header.ljust(widths[i]) for i, header in enumerate(headers)))
    rendered.append("  ".join("-" * width for width in widths))
    for row in rows:
        rendered.append("  ".join(cell.ljust(widths[i]) for i, cell in enumerate(row)))
    return "\n".join(rendered)


def opportunities_table(opportunities: Iterable[FundingOpportunity]) -> str:
    rows: List[List[str]] = []
    for item in opportunities:
        rows.append(
            [
                item.symbol,
                quote_label(item.long_leg),
                quote_label(item.short_leg),
                f"{funding_pct(item.long_leg.rate_per_hour)}/{funding_pct(item.short_leg.rate_per_hour)}",
                bps(item.spread_per_day),
                pct(item.spread_apr),
                f"${fmt_decimal(item.estimated_hourly_pnl_usd, 2)}",
                f"${fmt_decimal(item.estimated_daily_pnl_usd, 2)}",
                fmt_usd_optional(item.round_trip_cost_usd, 2),
                fmt_usd_optional(item.net_hourly_pnl_usd, 2),
                fmt_usd_optional(item.net_daily_pnl_usd, 2),
                fmt_optional_decimal(item.breakeven_hours, 2),
                f"${fmt_decimal(item.stop_loss_usd, 0)}/${fmt_decimal(item.take_profit_usd, 0)}",
                f"{fmt_price(item.long_take_profit_price)}/{fmt_price(item.long_stop_loss_price)}",
                f"{fmt_price(item.short_take_profit_price)}/{fmt_price(item.short_stop_loss_price)}",
                item.cadence,
                f"{bps(item.long_leg.rate_per_day)}/{bps(item.short_leg.rate_per_day)}",
            ]
        )
    if not rows:
        return "No opportunities passed the current filters."
    return table(
        rows,
        [
            "symbol",
            "long",
            "short",
            "leg 1h %",
            "spread bps/day",
            "spread APR",
            "1h pnl",
            "24h extrap",
            "rt cost",
            "net 1h",
            "net 24h",
            "BE hrs",
            "SL/TP",
            "long TP/SL",
            "short TP/SL",
            "cadence",
            "leg bps/day",
        ],
    )


def quote_summary_table(quotes: Iterable[FundingQuote], limit: int = 40) -> str:
    rows: List[List[str]] = []
    sorted_quotes = sorted(
        [quote for quote in quotes if quote.exchange != "errors"],
        key=lambda quote: (quote.symbol, quote.exchange),
    )
    for quote in sorted_quotes[:limit]:
        rows.append(
            [
                quote.symbol,
                quote.exchange,
                str(quote.raw_rate),
                quote.raw_rate_mode,
                quote.asset_class,
                funding_pct(quote.rate_per_hour),
                funding_pct(quote.rate_8h_equiv),
                bps(quote.rate_per_day),
                pct(quote.apr),
                fmt_optional_decimal(quote.entry_spread_bps, 2),
                fmt_decimal(quote.taker_fee_bps, 2),
                fmt_optional_decimal(quote.round_trip_cost_bps, 2),
                fmt_optional_decimal(quote.volume_24h_usd, 0),
            ]
        )
    if not rows:
        return "No quotes fetched."
    return table(
        rows,
        [
            "symbol",
            "exchange",
            "raw rate",
            "mode",
            "class",
            "1h funding",
            "8h equiv",
            "bps/day",
            "APR",
            "spread bps",
            "taker bps",
            "rt bps",
            "24h volume",
        ],
    )


def opportunities_json(opportunities: Iterable[FundingOpportunity]) -> str:
    payload = []
    for item in opportunities:
        payload.append(
            {
                "symbol": item.symbol,
                "long": {
                    "exchange": item.long_leg.exchange,
                    "symbol": item.long_leg.raw_symbol,
                    "bps_per_day": str(item.long_leg.rate_per_day * Decimal("10000")),
                    "funding_rate_1h": str(item.long_leg.rate_per_hour),
                    "funding_rate_1h_pct": str(item.long_leg.rate_per_hour * Decimal("100")),
                    "funding_rate_8h_equiv": str(item.long_leg.rate_8h_equiv),
                    "funding_rate_8h_equiv_pct": str(
                        item.long_leg.rate_8h_equiv * Decimal("100")
                    ),
                    "raw_rate": str(item.long_leg.raw_rate),
                    "raw_rate_mode": item.long_leg.raw_rate_mode,
                    "entry_reference_price": (
                        str(item.long_leg.mark_price) if item.long_leg.mark_price is not None else None
                    ),
                    "entry_spread_bps": (
                        str(item.long_leg.entry_spread_bps)
                        if item.long_leg.entry_spread_bps is not None
                        else None
                    ),
                    "taker_fee_bps": str(item.long_leg.taker_fee_bps),
                    "round_trip_cost_bps": (
                        str(item.long_leg.round_trip_cost_bps)
                        if item.long_leg.round_trip_cost_bps is not None
                        else None
                    ),
                    "take_profit_price": (
                        str(item.long_take_profit_price)
                        if item.long_take_profit_price is not None
                        else None
                    ),
                    "stop_loss_price": (
                        str(item.long_stop_loss_price)
                        if item.long_stop_loss_price is not None
                        else None
                    ),
                },
                "short": {
                    "exchange": item.short_leg.exchange,
                    "symbol": item.short_leg.raw_symbol,
                    "bps_per_day": str(item.short_leg.rate_per_day * Decimal("10000")),
                    "funding_rate_1h": str(item.short_leg.rate_per_hour),
                    "funding_rate_1h_pct": str(item.short_leg.rate_per_hour * Decimal("100")),
                    "funding_rate_8h_equiv": str(item.short_leg.rate_8h_equiv),
                    "funding_rate_8h_equiv_pct": str(
                        item.short_leg.rate_8h_equiv * Decimal("100")
                    ),
                    "raw_rate": str(item.short_leg.raw_rate),
                    "raw_rate_mode": item.short_leg.raw_rate_mode,
                    "entry_reference_price": (
                        str(item.short_leg.mark_price) if item.short_leg.mark_price is not None else None
                    ),
                    "entry_spread_bps": (
                        str(item.short_leg.entry_spread_bps)
                        if item.short_leg.entry_spread_bps is not None
                        else None
                    ),
                    "taker_fee_bps": str(item.short_leg.taker_fee_bps),
                    "round_trip_cost_bps": (
                        str(item.short_leg.round_trip_cost_bps)
                        if item.short_leg.round_trip_cost_bps is not None
                        else None
                    ),
                    "take_profit_price": (
                        str(item.short_take_profit_price)
                        if item.short_take_profit_price is not None
                        else None
                    ),
                    "stop_loss_price": (
                        str(item.short_stop_loss_price)
                        if item.short_stop_loss_price is not None
                        else None
                    ),
                },
                "spread_bps_per_day": str(item.spread_bps_per_day),
                "spread_apr": str(item.spread_apr),
                "notional_usd": str(item.notional_usd),
                "stop_loss_usd": str(item.stop_loss_usd),
                "take_profit_usd": str(item.take_profit_usd),
                "trigger_move_fraction": str(item.risk_move_fraction),
                "estimated_daily_pnl_usd": str(item.estimated_daily_pnl_usd),
                "estimated_hourly_pnl_usd": str(item.estimated_hourly_pnl_usd),
                "estimated_yearly_pnl_usd": str(item.estimated_yearly_pnl_usd),
                "round_trip_cost_usd": (
                    str(item.round_trip_cost_usd) if item.round_trip_cost_usd is not None else None
                ),
                "net_hourly_pnl_usd": (
                    str(item.net_hourly_pnl_usd) if item.net_hourly_pnl_usd is not None else None
                ),
                "net_daily_pnl_usd": (
                    str(item.net_daily_pnl_usd) if item.net_daily_pnl_usd is not None else None
                ),
                "breakeven_hours": (
                    str(item.breakeven_hours) if item.breakeven_hours is not None else None
                ),
                "cadence": item.cadence,
                "notes": item.notes,
            }
        )
    return json.dumps(payload, indent=2, sort_keys=True)
