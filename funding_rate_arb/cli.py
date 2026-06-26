import argparse
from decimal import Decimal
from typing import List, Optional

from .arb import find_opportunities
from .clients import FetchError, canonical_symbol, fetch_all
from .formatting import opportunities_json, opportunities_table, quote_summary_table


DEFAULT_EXCHANGES = ["variational", "hyperliquid", "lighter"]


def decimal_arg(value: str) -> Decimal:
    try:
        return Decimal(value)
    except Exception as exc:
        raise argparse.ArgumentTypeError(f"invalid decimal: {value}") from exc


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="funding-rate-arb",
        description="Scan delta-neutral funding-rate opportunities.",
    )
    parser.add_argument(
        "--exchange",
        action="append",
        choices=DEFAULT_EXCHANGES,
        help="Exchange to fetch. Repeatable. Defaults to all supported exchanges.",
    )
    parser.add_argument(
        "--require-exchange",
        default="variational",
        help="Require this exchange to be one leg of every opportunity.",
    )
    parser.add_argument(
        "--symbol",
        action="append",
        help="Only scan this canonical symbol. Repeatable, comma-separated values allowed.",
    )
    parser.add_argument(
        "--asset-class",
        choices=["rwa", "all"],
        default="rwa",
        help="Default is rwa. Use all to include crypto and other perps.",
    )
    parser.add_argument(
        "--variational-rate-mode",
        choices=["annualized", "daily", "interval"],
        default="annualized",
        help=(
            "How to interpret Variational funding_rate. Default annualized because "
            "live values are APR-sized; use interval if you confirm the value is per funding period."
        ),
    )
    parser.add_argument("--notional-usd", type=decimal_arg, default=Decimal("10000"))
    parser.add_argument("--stop-loss-usd", type=decimal_arg, default=Decimal("500"))
    parser.add_argument(
        "--take-profit-usd",
        type=decimal_arg,
        default=None,
        help="Defaults to the same USD amount as --stop-loss-usd.",
    )
    parser.add_argument("--min-daily-bps", type=decimal_arg, default=Decimal("5"))
    parser.add_argument("--min-volume-usd", type=decimal_arg, default=Decimal("100000"))
    parser.add_argument("--min-open-interest-usd", type=decimal_arg, default=Decimal("50000"))
    parser.add_argument(
        "--max-entry-spread-bps",
        type=decimal_arg,
        default=Decimal("50"),
        help="Only applied when a venue publishes bid/ask quote data.",
    )
    parser.add_argument(
        "--more-often-threshold-bps",
        type=decimal_arg,
        default=Decimal("20"),
        help="Label opportunities at or above this daily spread as intraday review.",
    )
    parser.add_argument("--limit", type=int, default=15)
    parser.add_argument("--timeout", type=float, default=15.0)
    parser.add_argument("--json", action="store_true", help="Print opportunities as JSON.")
    parser.add_argument(
        "--show-quotes",
        action="store_true",
        help="Print normalized quote summary before opportunities.",
    )
    return parser


def main(argv: Optional[List[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    exchanges = args.exchange or DEFAULT_EXCHANGES
    wanted = None
    if args.symbol:
        wanted = set()
        for value in args.symbol:
            wanted.update(canonical_symbol(item) for item in value.split(",") if item.strip())
    try:
        quotes = fetch_all(
            exchanges=exchanges,
            variational_rate_mode=args.variational_rate_mode,
            timeout=args.timeout,
            symbols=wanted,
            asset_class_filter=args.asset_class,
        )
    except FetchError as exc:
        parser.error(str(exc))
        return 2

    take_profit_usd = args.take_profit_usd
    if take_profit_usd is None:
        take_profit_usd = args.stop_loss_usd

    if args.symbol:
        quotes = [quote for quote in quotes if quote.exchange == "errors" or quote.symbol in wanted]

    if args.asset_class != "all":
        quotes = [
            quote
            for quote in quotes
            if quote.exchange == "errors" or quote.asset_class == args.asset_class
        ]

    errors = [quote.metadata.get("errors") for quote in quotes if quote.exchange == "errors"]
    opportunities = find_opportunities(
        quotes,
        require_exchange=args.require_exchange,
        min_daily_bps=args.min_daily_bps,
        notional_usd=args.notional_usd,
        min_volume_usd=args.min_volume_usd,
        min_open_interest_usd=args.min_open_interest_usd,
        max_entry_spread_bps=args.max_entry_spread_bps,
        stop_loss_usd=args.stop_loss_usd,
        take_profit_usd=take_profit_usd,
        more_often_threshold_bps=args.more_often_threshold_bps,
        limit=args.limit,
    )

    if args.json:
        print(opportunities_json(opportunities))
    else:
        if args.show_quotes:
            print(quote_summary_table(quotes))
            print()
        print(opportunities_table(opportunities))
        if errors:
            print()
            print("Fetch warnings:")
            for error in errors:
                print(f"- {error}")
    return 0
