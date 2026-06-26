from dataclasses import dataclass, field
from decimal import Decimal
from typing import Dict, Optional


DAYS_PER_YEAR = Decimal("365")
HOURS_PER_DAY = Decimal("24")


@dataclass
class FundingQuote:
    exchange: str
    symbol: str
    raw_symbol: str
    rate_per_period: Decimal
    interval_hours: Decimal
    raw_rate: Decimal
    raw_rate_mode: str
    mark_price: Optional[Decimal] = None
    volume_24h_usd: Optional[Decimal] = None
    open_interest_usd: Optional[Decimal] = None
    entry_spread_bps: Optional[Decimal] = None
    taker_fee_bps: Decimal = Decimal("0")
    maker_fee_bps: Decimal = Decimal("0")
    asset_class: str = "unknown"
    updated_at: Optional[str] = None
    source: str = ""
    metadata: Dict[str, str] = field(default_factory=dict)

    @property
    def rate_per_day(self) -> Decimal:
        if self.interval_hours <= 0:
            return Decimal("0")
        return self.rate_per_period * (HOURS_PER_DAY / self.interval_hours)

    @property
    def rate_per_hour(self) -> Decimal:
        return self.rate_per_day / HOURS_PER_DAY

    @property
    def rate_8h_equiv(self) -> Decimal:
        return self.rate_per_hour * Decimal("8")

    @property
    def apr(self) -> Decimal:
        return self.rate_per_day * DAYS_PER_YEAR

    def long_carry_per_day(self) -> Decimal:
        return -self.rate_per_day

    def short_carry_per_day(self) -> Decimal:
        return self.rate_per_day

    @property
    def round_trip_cost_bps(self) -> Optional[Decimal]:
        if self.entry_spread_bps is None:
            return None
        return self.entry_spread_bps + (self.taker_fee_bps * Decimal("2"))


@dataclass
class FundingOpportunity:
    symbol: str
    long_leg: FundingQuote
    short_leg: FundingQuote
    spread_per_day: Decimal
    notional_usd: Decimal
    estimated_daily_pnl_usd: Decimal
    estimated_yearly_pnl_usd: Decimal
    stop_loss_usd: Decimal
    take_profit_usd: Decimal
    cadence: str
    notes: str

    @property
    def spread_bps_per_day(self) -> Decimal:
        return self.spread_per_day * Decimal("10000")

    @property
    def spread_apr(self) -> Decimal:
        return self.spread_per_day * DAYS_PER_YEAR

    @property
    def estimated_hourly_pnl_usd(self) -> Decimal:
        return self.estimated_daily_pnl_usd / HOURS_PER_DAY

    @property
    def round_trip_cost_usd(self) -> Optional[Decimal]:
        long_cost = self.long_leg.round_trip_cost_bps
        short_cost = self.short_leg.round_trip_cost_bps
        if long_cost is None or short_cost is None:
            return None
        return self.notional_usd * ((long_cost + short_cost) / Decimal("10000"))

    @property
    def net_hourly_pnl_usd(self) -> Optional[Decimal]:
        if self.round_trip_cost_usd is None:
            return None
        return self.estimated_hourly_pnl_usd - self.round_trip_cost_usd

    @property
    def net_daily_pnl_usd(self) -> Optional[Decimal]:
        if self.round_trip_cost_usd is None:
            return None
        return self.estimated_daily_pnl_usd - self.round_trip_cost_usd

    @property
    def breakeven_hours(self) -> Optional[Decimal]:
        if self.round_trip_cost_usd is None or self.estimated_hourly_pnl_usd <= 0:
            return None
        return self.round_trip_cost_usd / self.estimated_hourly_pnl_usd

    @property
    def risk_move_fraction(self) -> Decimal:
        if self.notional_usd <= 0:
            return Decimal("0")
        return self.stop_loss_usd / self.notional_usd

    @property
    def reward_move_fraction(self) -> Decimal:
        if self.notional_usd <= 0:
            return Decimal("0")
        return self.take_profit_usd / self.notional_usd

    def _price_for_fraction(self, quote: FundingQuote, fraction: Decimal) -> Optional[Decimal]:
        if quote.mark_price is None:
            return None
        return quote.mark_price * fraction

    @property
    def long_take_profit_price(self) -> Optional[Decimal]:
        return self._price_for_fraction(
            self.long_leg,
            Decimal("1") + self.reward_move_fraction,
        )

    @property
    def long_stop_loss_price(self) -> Optional[Decimal]:
        return self._price_for_fraction(
            self.long_leg,
            Decimal("1") - self.risk_move_fraction,
        )

    @property
    def short_take_profit_price(self) -> Optional[Decimal]:
        return self._price_for_fraction(
            self.short_leg,
            Decimal("1") - self.reward_move_fraction,
        )

    @property
    def short_stop_loss_price(self) -> Optional[Decimal]:
        return self._price_for_fraction(
            self.short_leg,
            Decimal("1") + self.risk_move_fraction,
        )
