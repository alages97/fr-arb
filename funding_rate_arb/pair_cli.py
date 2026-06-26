import argparse
import json
from decimal import Decimal
from typing import List, Optional

from .clients import canonical_symbol
from .pair_trade import PairCandidate, analyze_pairs


def decimal_arg(value: str) -> Decimal:
    try:
        return Decimal(value)
    except Exception as exc:
        raise argparse.ArgumentTypeError(f"invalid decimal: {value}") from exc


def symbol_list(values: Optional[List[str]]) -> Optional[List[str]]:
    if not values:
        return None
    symbols: List[str] = []
    for value in values:
        symbols.extend(canonical_symbol(item) for item in value.split(",") if item.strip())
    return symbols


def fmt_float(value: Optional[float], places: int = 2) -> str:
    if value is None:
        return "-"
    return f"{value:.{places}f}"


def fmt_decimal(value: Decimal, places: int = 0) -> str:
    quant = Decimal("1").scaleb(-places)
    return f"{value.quantize(quant):,f}"


def table(rows: List[List[str]], headers: List[str]) -> str:
    widths = [len(header) for header in headers]
    for row in rows:
        for index, cell in enumerate(row):
            widths[index] = max(widths[index], len(cell))
    rendered = ["  ".join(header.ljust(widths[i]) for i, header in enumerate(headers))]
    rendered.append("  ".join("-" * width for width in widths))
    for row in rows:
        rendered.append("  ".join(cell.ljust(widths[i]) for i, cell in enumerate(row)))
    return "\n".join(rendered)


def candidate_rows(candidates: List[PairCandidate]) -> List[List[str]]:
    rows: List[List[str]] = []
    for item in candidates:
        if item.z_score > 0:
            hedge = f"long {item.x_symbol} {item.hedge_ratio:.2f}x / short {item.y_symbol} 1.00x"
        else:
            hedge = f"long {item.y_symbol} 1.00x / short {item.x_symbol} {item.hedge_ratio:.2f}x"
        rows.append(
            [
                f"{item.x_symbol}/{item.y_symbol}",
                item.direction,
                hedge,
                fmt_float(item.z_score, 2),
                fmt_float(item.correlation, 2),
                fmt_float(item.hedge_ratio, 2),
                fmt_float(item.half_life_hours, 1),
                str(item.observations),
                item.x_coin,
                item.y_coin,
                fmt_decimal(item.x_volume_24h, 0),
                fmt_decimal(item.y_volume_24h, 0),
            ]
        )
    return rows


def candidates_table(candidates: List[PairCandidate]) -> str:
    if not candidates:
        return "No pair candidates passed the current filters."
    return table(
        candidate_rows(candidates),
        [
            "pair",
            "suggestion",
            "hedge hint",
            "z",
            "corr",
            "beta",
            "half-life h",
            "obs",
            "x source",
            "y source",
            "x vol",
            "y vol",
        ],
    )


def candidates_json(candidates: List[PairCandidate]) -> str:
    payload = []
    for item in candidates:
        payload.append(
            {
                "pair": [item.x_symbol, item.y_symbol],
                "source_coins": [item.x_coin, item.y_coin],
                "suggestion": item.direction,
                "hedge_hint": (
                    f"long {item.x_symbol} {item.hedge_ratio:.2f}x / short {item.y_symbol} 1.00x"
                    if item.z_score > 0
                    else f"long {item.y_symbol} 1.00x / short {item.x_symbol} {item.hedge_ratio:.2f}x"
                ),
                "z_score": item.z_score,
                "correlation": item.correlation,
                "hedge_ratio_beta": item.hedge_ratio,
                "half_life_hours": item.half_life_hours,
                "observations": item.observations,
                "prices": {item.x_symbol: item.x_price, item.y_symbol: item.y_price},
                "volume_24h_usd": {
                    item.x_symbol: str(item.x_volume_24h),
                    item.y_symbol: str(item.y_volume_24h),
                },
                "score": item.score,
                "trade_venue_filter": "both symbols listed on Variational",
            }
        )
    return json.dumps(payload, indent=2, sort_keys=True)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="pair-trade-analyzer",
        description="Find same-venue long/short pair trade candidates using Hyperliquid history and Variational listings.",
    )
    parser.add_argument(
        "--dex",
        action="append",
        default=None,
        help="Hyperliquid source dex: all, main, xyz, hyna, etc. Repeatable. Default: all.",
    )
    parser.add_argument(
        "--symbol",
        action="append",
        help="Restrict analysis to symbols. Repeatable, comma-separated values allowed.",
    )
    parser.add_argument("--lookback-days", type=int, default=30)
    parser.add_argument("--interval", default="1h")
    parser.add_argument("--max-symbols", type=int, default=40)
    parser.add_argument("--min-volume-usd", type=decimal_arg, default=Decimal("1000000"))
    parser.add_argument("--min-points", type=int, default=100)
    parser.add_argument("--min-correlation", type=float, default=0.7)
    parser.add_argument("--min-abs-z", type=float, default=1.5)
    parser.add_argument("--max-half-life-hours", type=float, default=168.0)
    parser.add_argument("--workers", type=int, default=8)
    parser.add_argument("--timeout", type=float, default=15.0)
    parser.add_argument("--limit", type=int, default=20)
    parser.add_argument("--json", action="store_true")
    return parser


def main(argv: Optional[List[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    candidates, sources = analyze_pairs(
        dexes=args.dex or ["all"],
        symbols=symbol_list(args.symbol),
        lookback_days=args.lookback_days,
        interval=args.interval,
        max_symbols=args.max_symbols,
        min_volume_usd=args.min_volume_usd,
        min_points=args.min_points,
        min_correlation=args.min_correlation,
        min_abs_z=args.min_abs_z,
        max_half_life_hours=args.max_half_life_hours,
        timeout=args.timeout,
        workers=args.workers,
        limit=args.limit,
    )
    if args.json:
        print(candidates_json(candidates))
    else:
        print(candidates_table(candidates))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
