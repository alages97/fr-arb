from decimal import Decimal
import unittest

from funding_rate_arb.arb import find_opportunities
from funding_rate_arb.clients import (
    canonical_symbol,
    propagate_asset_classes,
    variational_rate_to_period,
)
from funding_rate_arb.models import FundingQuote


def quote(
    exchange,
    symbol,
    daily_bps,
    mark_price="100",
    asset_class="unknown",
    spread_bps=None,
    taker_fee_bps="0",
):
    return FundingQuote(
        exchange=exchange,
        symbol=symbol,
        raw_symbol=symbol,
        rate_per_period=Decimal(daily_bps) / Decimal("10000"),
        interval_hours=Decimal("24"),
        raw_rate=Decimal(daily_bps) / Decimal("10000"),
        raw_rate_mode="daily",
        mark_price=Decimal(mark_price),
        volume_24h_usd=Decimal("1000000"),
        open_interest_usd=Decimal("1000000"),
        entry_spread_bps=Decimal(spread_bps) if spread_bps is not None else None,
        taker_fee_bps=Decimal(taker_fee_bps),
        asset_class=asset_class,
    )


class FundingArbTests(unittest.TestCase):
    def test_variational_annualized_rate_converts_to_period_rate(self):
        period = variational_rate_to_period(
            raw_rate=Decimal("0.365"),
            interval_hours=Decimal("8"),
            mode="annualized",
        )
        self.assertEqual(period, Decimal("0.0003333333333333333333333333333"))

    def test_find_opportunity_longs_lower_rate_and_shorts_higher_rate(self):
        opportunities = find_opportunities(
            [
                quote("variational", "BTC", "1"),
                quote("hyperliquid", "BTC", "11"),
            ],
            min_daily_bps=Decimal("1"),
            notional_usd=Decimal("10000"),
        )
        self.assertEqual(len(opportunities), 1)
        opp = opportunities[0]
        self.assertEqual(opp.long_leg.exchange, "variational")
        self.assertEqual(opp.short_leg.exchange, "hyperliquid")
        self.assertEqual(opp.spread_bps_per_day, Decimal("10.0000"))
        self.assertEqual(opp.estimated_daily_pnl_usd, Decimal("10.0000"))

    def test_find_opportunity_can_short_variational_when_it_has_higher_rate(self):
        opportunities = find_opportunities(
            [
                quote("variational", "ETH", "20"),
                quote("lighter", "ETH", "-5"),
            ],
            min_daily_bps=Decimal("1"),
            notional_usd=Decimal("10000"),
        )
        self.assertEqual(len(opportunities), 1)
        self.assertEqual(opportunities[0].long_leg.exchange, "lighter")
        self.assertEqual(opportunities[0].short_leg.exchange, "variational")

    def test_requires_variational_leg_by_default(self):
        opportunities = find_opportunities(
            [
                quote("hyperliquid", "SOL", "1"),
                quote("lighter", "SOL", "10"),
            ],
            min_daily_bps=Decimal("1"),
        )
        self.assertEqual(opportunities, [])

    def test_symbol_aliases(self):
        self.assertEqual(canonical_symbol("UBTC"), "BTC")
        self.assertEqual(canonical_symbol("eth"), "ETH")

    def test_normalized_hourly_and_8h_equivalent_rates(self):
        q = FundingQuote(
            exchange="lighter",
            symbol="MRVL",
            raw_symbol="MRVL",
            rate_per_period=Decimal("0.005112"),
            interval_hours=Decimal("8"),
            raw_rate=Decimal("0.005112"),
            raw_rate_mode="8h",
        )
        self.assertEqual(q.rate_per_hour, Decimal("0.000639"))
        self.assertEqual(q.rate_8h_equiv, Decimal("0.005112"))

    def test_tp_sl_prices_use_same_usd_target_per_leg(self):
        opportunities = find_opportunities(
            [
                quote("variational", "AAPL", "1", mark_price="100"),
                quote("lighter", "AAPL", "11", mark_price="200"),
            ],
            min_daily_bps=Decimal("1"),
            notional_usd=Decimal("10000"),
            stop_loss_usd=Decimal("500"),
            take_profit_usd=Decimal("500"),
        )
        opp = opportunities[0]
        self.assertEqual(opp.long_take_profit_price, Decimal("105.00"))
        self.assertEqual(opp.long_stop_loss_price, Decimal("95.00"))
        self.assertEqual(opp.short_take_profit_price, Decimal("190.00"))
        self.assertEqual(opp.short_stop_loss_price, Decimal("210.00"))

    def test_propagates_lighter_rwa_class_to_same_symbol_on_other_exchanges(self):
        quotes = [
            quote("variational", "NVDA", "1", asset_class="unknown"),
            quote("lighter", "NVDA", "2", asset_class="rwa"),
        ]
        propagate_asset_classes(quotes)
        self.assertEqual(quotes[0].asset_class, "rwa")

    def test_net_pnl_subtracts_round_trip_spread_and_taker_fees(self):
        opportunities = find_opportunities(
            [
                quote("variational", "MRVL", "0", spread_bps="2", taker_fee_bps="1"),
                quote("lighter", "MRVL", "24", spread_bps="3", taker_fee_bps="0"),
            ],
            min_daily_bps=Decimal("1"),
            notional_usd=Decimal("10000"),
        )
        opp = opportunities[0]
        self.assertEqual(opp.estimated_hourly_pnl_usd, Decimal("1.0000"))
        self.assertEqual(opp.estimated_daily_pnl_usd, Decimal("24.0000"))
        self.assertEqual(opp.round_trip_cost_usd, Decimal("7.0000"))
        self.assertEqual(opp.net_hourly_pnl_usd, Decimal("-6.0000"))
        self.assertEqual(opp.net_daily_pnl_usd, Decimal("17.0000"))
        self.assertEqual(opp.breakeven_hours, Decimal("7"))


if __name__ == "__main__":
    unittest.main()
