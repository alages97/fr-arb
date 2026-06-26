# funding-rate-arb

Local scanner for delta-neutral perp funding opportunities across:

- Variational Omni public stats API
- Hyperliquid public info API
- Lighter public funding-rate API

The default ranking requires one leg on Variational, so the output is aligned with farming Variational activity while hedging the other side elsewhere.
The default scan now focuses on RWA-style markets because those are the intended volume-farming targets.

## Quick Start

```bash
cd /Users/alages/funding-rate-arb
python3 -m funding_rate_arb --show-quotes
```

Install an editable command if you want:

```bash
python3 -m pip install -e .
funding-rate-arb --notional-usd 25000
```

## What The Scanner Does

For each shared symbol, the scanner compares normalized daily funding:

- Long the venue with the lower funding rate.
- Short the venue with the higher funding rate.
- Match equal USD notional on both legs.
- Estimate carry as `(short_leg_daily_rate - long_leg_daily_rate) * notional`.
- Show `1h pnl` plus `24h extrap`; the 24h number assumes the current spread persists for a full day.
- Estimate round-trip execution cost from bid/ask spread plus taker fees, then show net PnL.
- Show per-leg TP/SL trigger prices using current mark/last price as the entry reference.

Positive funding follows the standard perp convention: longs pay shorts. Negative funding means shorts pay longs.
With the default `$10,000` notional and `$500` TP/SL, each leg uses a 5% trigger distance. For example, a long entered at `100` gets TP `105` and SL `95`; a short entered at `100` gets TP `95` and SL `105`.

## Useful Commands

```bash
# Top Variational-centered RWA opportunities for $10k per leg.
python3 -m funding_rate_arb

# RWA watchlist with default $500 SL and matching $500 TP per leg.
python3 -m funding_rate_arb --symbol AAPL,NVDA,TSLA,COIN,QQQ,SPY

# Crypto/majors scan if you want to temporarily leave RWA mode.
python3 -m funding_rate_arb --asset-class all --symbol BTC,ETH,SOL,HYPE

# Include Hyperliquid HIP-3 markets such as hyna:HYPE or xyz:MRVL.
python3 -m funding_rate_arb --asset-class all --symbol HYPE --show-quotes --min-daily-bps 0

# Find same-venue pair-trade candidates using Hyperliquid history,
# filtered to symbols also listed on Variational.
python3 -m funding_rate_arb.pair_cli --dex all --max-symbols 40

# Focus the pair analyzer on a custom watchlist.
python3 -m funding_rate_arb.pair_cli --symbol BTC,ETH,SOL,HYPE,NVDA,TSLA,MRVL,MU,DRAM

# Loosen filters if you want to see smaller or less liquid markets.
python3 -m funding_rate_arb --min-daily-bps 1 --min-volume-usd 0 --min-open-interest-usd 0

# Change risk targets; TP defaults to the same value as SL when omitted.
python3 -m funding_rate_arb --stop-loss-usd 500 --take-profit-usd 500

# JSON for later Telegram bot integration.
python3 -m funding_rate_arb --json

# If Variational confirms funding_rate is per funding interval rather than APR.
python3 -m funding_rate_arb --variational-rate-mode interval
```

## Defaults

- `--require-exchange variational`
- `--asset-class rwa`
- `--variational-rate-mode annualized`
- `--notional-usd 10000`
- `--stop-loss-usd 500`
- `--take-profit-usd 500`
- `--min-daily-bps 5`
- `--min-volume-usd 100000`
- `--min-open-interest-usd 50000`
- `--max-entry-spread-bps 50`
- `--more-often-threshold-bps 20`

The `cadence` column is `daily` unless the projected spread is at least `--more-often-threshold-bps` per day, in which case it is labeled `intraday`.

The table columns `long TP/SL` and `short TP/SL` are price levels computed from the entry reference price currently available from the APIs. Recalculate from your actual fill prices before placing live orders.

Lighter's current `funding-rates` endpoint is treated as an 8-hour decimal-equivalent rate. For example, a raw value of `0.005112` normalizes to `0.0639%` for one hour and `1.5336%` for a 24-hour extrapolation.

Use `--show-quotes` to see both normalized columns:

- `1h funding`: normalized hourly funding percentage, usually the best field to compare with UI.
- `8h equiv`: normalized 8-hour equivalent percentage, useful for CEX-style displays.

Cost assumptions:

- Variational spread comes from the public `quotes` object, using the `size_1k` bid/ask when available.
- Lighter spread comes from `orderBookOrders?limit=1`.
- Lighter taker/maker fees come from `orderBookDetails`; those fee values are documented as percentages and converted to bps.
- Round-trip cost assumes taker entry and taker exit on both legs: `spread_bps + 2 * taker_fee_bps` per venue.
- `net 1h` and `net 24h` subtract that round-trip cost from gross funding carry.

Price formulas:

- Long TP: `entry_price * (1 + take_profit_usd / notional_usd)`
- Long SL: `entry_price * (1 - stop_loss_usd / notional_usd)`
- Short TP: `entry_price * (1 - take_profit_usd / notional_usd)`
- Short SL: `entry_price * (1 + stop_loss_usd / notional_usd)`

## Variational Rate Unit Caveat

Variational's docs describe `funding_rate` as a decimal and publish `funding_interval_s`, but they do not explicitly say whether the rate is APR, daily, or per funding interval. The live values look APR-sized on major markets, so this repo defaults to `--variational-rate-mode annualized`.

The report still shows the raw rate mode when using `--show-quotes`. If Variational clarifies that the value is per-period, rerun with `--variational-rate-mode interval`.

## API Sources

- Variational: `GET https://omni-client-api.prod.ap-northeast-1.variational.io/metadata/stats`
- Hyperliquid: `POST https://api.hyperliquid.xyz/info` with `{"type":"metaAndAssetCtxs"}`
- Hyperliquid HIP-3: `POST https://api.hyperliquid.xyz/info` with `{"type":"perpDexs"}`, then `{"type":"metaAndAssetCtxs","dex":"<dex>"}`
- Lighter: `GET https://mainnet.zklighter.elliot.ai/api/v1/funding-rates`
- Lighter market metadata: `GET https://mainnet.zklighter.elliot.ai/api/v1/orderBookDetails?filter=perp`

## Risk Notes

This is a scanner, not execution software. Funding can flip quickly, venues can have different mark/index behavior, symbols may not be perfectly fungible, and basis moves can dominate funding carry. Check borrow/margin, execution spread, liquidation distance, and position caps before trading.
