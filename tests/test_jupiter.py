"""Checks for Jupiter fees, borrow rates and account decoding. No network is used.

Worked examples and "November 2026 parameters" come from
https://docs.jup.ag/user-docs/trade/perps/fees
The fixture holds raw custody accounts read from Solana on 2026-12-01, with the values a
second decoder, driven by Jupiter's on-chain account layout, read from the same bytes.
"""
import base64
import json
from pathlib import Path

import pytest

from jupiter import CUSTODIES, decode_custody, parse_jupiter
from pricing import (
    JupiterFeeParams,
    borrow_cost,
    current_imbalance,
    jump_rate_yearly,
    jupiter_round_trip,
    jupiter_trade_fee,
    trade_flow,
    utilization,
)
from snapshot import DATA_DIR, load_jupiter, save_jupiter
from venues import MARKETS

FIXTURE = json.loads(
    (Path(__file__).parent / "fixtures" / "jupiter_accounts_2026-12-01.json").read_text()
)
# SOL parameters printed in the docs' worked example
SOL = JupiterFeeParams(6, 6, 3_750_000_000_000_000, 1_000_000, 1, 1.25, 100)


def test_docs_base_and_linear_fee_on_10_000():
    fee = jupiter_trade_fee(10_000, "long", "open", SOL)
    assert (fee.base_bps, fee.linear_bps, fee.additive_bps) == (6, 1, 0)
    assert fee.base_usd == pytest.approx(6.00)
    assert fee.price_impact_usd == pytest.approx(1.00)


def test_docs_additive_fee_on_1_720_000():
    fee = jupiter_trade_fee(1_720_000, "long", "open", SOL)
    assert (fee.linear_bps, fee.additive_bps, fee.total_bps) == (5, 2, 13)
    assert fee.price_impact_usd == pytest.approx(1_204)


def test_docs_trade_that_reduces_imbalance_pays_no_additive_fee():
    # Imbalance +2.5M; a 500k short brings it to +2M, still above the threshold
    fee = jupiter_trade_fee(500_000, "short", "open", SOL, imbalance_usd=2_500_000)
    assert fee.additive_bps == 0


def test_docs_one_basis_point_per_started_375_000():
    assert jupiter_trade_fee(375_000, "long", "open", SOL).linear_bps == 1
    assert jupiter_trade_fee(375_001, "long", "open", SOL).linear_bps == 2


def test_imbalance_from_others_adds_to_the_fee():
    # By hand: 2.1M / 1M = 2.1, 2.1^1.25 = 2.53, rounded up to 3 bps
    fee = jupiter_trade_fee(100_000, "long", "open", SOL, imbalance_usd=2_000_000)
    assert (fee.linear_bps, fee.additive_bps, fee.total_bps) == (1, 3, 10)


def test_short_mirrors_long():
    for imbalance in (0, 800_000, -3_000_000):
        long = jupiter_trade_fee(1_500_000, "long", "open", SOL, imbalance)
        short = jupiter_trade_fee(1_500_000, "short", "open", SOL, -imbalance)
        assert long == short


def test_flipping_the_imbalance_past_the_threshold_pays():
    fee = jupiter_trade_fee(3_500_000, "short", "open", SOL, imbalance_usd=2_000_000)
    assert fee.additive_bps > 0  # +2.0M becomes -1.5M


def test_total_is_capped():
    assert jupiter_trade_fee(100_000_000, "long", "open", SOL).total_bps == 100


@pytest.mark.parametrize(
    "direction, action, sign",
    [("long", "open", 1), ("short", "close", 1), ("short", "open", -1), ("long", "close", -1)],
)
def test_flow_direction_follows_docs(direction, action, sign):
    assert trade_flow(10.0, direction, action) == 10.0 * sign


def buckets(**by_index):
    values = [0] * 60
    for name, usd in by_index.items():
        values[int(name[1:])] = usd * 1_000_000
    return values


def test_imbalance_counts_only_the_past_60_seconds():
    updated = 6_000 + 10  # index 10
    stored = buckets(i10=5, i9=7, i11=100)  # index 11 is 59 seconds before `updated`
    assert current_imbalance(stored, updated, updated) == 112
    assert current_imbalance(stored, updated, updated + 1) == 12  # index 11 is now 60 s old
    assert current_imbalance(stored, updated, updated + 59) == 5
    assert current_imbalance(stored, updated, updated + 60) == 0


def test_imbalance_needs_60_buckets():
    with pytest.raises(ValueError):
        current_imbalance([0] * 59, 0, 0)


def test_docs_borrow_example():
    # 10,000 USD at 0.0016% per hour: 0.16 per hour, about 3.84 per day
    assert borrow_cost(10_000, 0.000016, 1) == pytest.approx(0.16)
    assert borrow_cost(10_000, 0.000016, 24) == pytest.approx(3.84)


def test_borrow_curve_passes_through_its_three_points():
    curve = dict(minimum=0.10, target=0.35, maximum=1.50, target_utilization=0.8)
    assert jump_rate_yearly(0.0, **curve) == pytest.approx(0.10)
    assert jump_rate_yearly(0.4, **curve) == pytest.approx(0.225)  # halfway to the target
    assert jump_rate_yearly(0.8, **curve) == pytest.approx(0.35)
    assert jump_rate_yearly(1.0, **curve) == pytest.approx(1.50)


def test_debt_counts_as_both_owned_and_locked():
    assert utilization(owned=60, locked=20, debt=40) == pytest.approx(0.6)
    assert utilization(owned=0, locked=0) == 0


@pytest.mark.parametrize("symbol", CUSTODIES)
def test_decoder_matches_second_decoder_on_real_accounts(symbol):
    account = FIXTURE["accounts"][list(CUSTODIES).index(symbol)]
    decoded = decode_custody(base64.b64decode(account["data"][0]))
    assert decoded == FIXTURE["expected"][symbol]


@pytest.mark.parametrize(
    "symbol, threshold, exponent",
    [("SOL", 1_000_000, 1.25), ("ETH", 500_000, 1.35), ("BTC", 750_000, 1.25)],
)
def test_real_parameters_match_the_docs(symbol, threshold, exponent):
    markets = {m.symbol: m for m in parse_jupiter(FIXTURE["slot"], FIXTURE["accounts"])}
    params = markets[symbol].params
    assert (params.open_fee_bps, params.close_fee_bps, params.max_fee_bps) == (6, 6, 100)
    assert (params.imbalance_threshold_usd, params.exponent) == (threshold, exponent)
    assert 0 < markets[symbol].long_utilization < 1
    assert 0 < markets[symbol].short_borrow_hourly < 0.001


def test_rejects_wrong_owner_and_wrong_account_type():
    accounts = [dict(a) for a in FIXTURE["accounts"]]
    accounts[0]["owner"] = "someone else"
    with pytest.raises(ValueError):
        parse_jupiter(1, accounts)
    with pytest.raises(ValueError):
        decode_custody(bytes(2_000))


def test_snapshot_round_trip(tmp_path):
    markets = parse_jupiter(FIXTURE["slot"], FIXTURE["accounts"])
    path = tmp_path / "jupiter_custody_2026-01-05.csv"
    save_jupiter(path, markets)
    assert [load_jupiter(path, m.symbol) for m in markets] == markets
    with pytest.raises(FileExistsError):
        save_jupiter(path, markets)


@pytest.mark.parametrize(
    "path", sorted(DATA_DIR.glob("jupiter_custody_*.csv")), ids=lambda p: p.name
)
@pytest.mark.parametrize("symbol", MARKETS)
def test_saved_jupiter_values_are_plausible(path, symbol):
    market = load_jupiter(path, symbol)
    assert market.params.open_fee_bps == 6  # docs base fee
    assert market.max_position_usd > 0
    assert 0 <= market.long_utilization <= 1 and 0 <= market.short_utilization <= 1
    assert market.time_utc.date().isoformat() == path.stem.split("_")[-1]


def test_borrow_rates_worked_from_the_raw_account_fields():
    # Raw fields of the 2026-12-01 fixture, put through Jupiter's documented curve.
    # SOL long: SOL custody, no debt, 10% to 35% a year up to 80% utilization
    long_used = 472_453_711_154_024 / 4_698_060_812_189_631
    long_hourly = (0.10 + (0.35 - 0.10) * long_used / 0.8) / 8_760
    # Short: USDC custody, 0% to 8.5% up to 90%; debt less accrued interest, divided by 1e9
    debt = (103_591_580_007_643_297_355_069 - 95_252_500_096_570_917) / 1_000_000_000
    short_used = (14_722_145_740_109 + debt) / (91_813_300_255_719 + debt)
    short_hourly = (0.085 * short_used / 0.9) / 8_760
    sol = parse_jupiter(FIXTURE["slot"], FIXTURE["accounts"])[0]
    assert sol.long_borrow_hourly == pytest.approx(long_hourly, rel=1e-9)
    assert sol.short_borrow_hourly == pytest.approx(short_hourly, rel=1e-9)


def test_round_trip_charges_the_open_and_close_fees():
    params = JupiterFeeParams(6, 9, 3_750_000_000_000_000, 1_000_000, 1, 1.25, 100)
    trip = jupiter_round_trip(10_000, "long", params, 0.0)
    # By hand: open 6 + 1 bp, close 9 + 1 bp, on 10,000 USD
    assert (trip.opening.total_usd, trip.closing.total_usd) == pytest.approx((7.0, 10.0))


def test_a_closed_market_does_not_hide_the_others(monkeypatch):
    import jupiter

    real = jupiter.decode_custody
    seen = []

    def first_closed(data):
        seen.append(data)
        return real(data) | ({"allow_open": False} if len(seen) == 1 else {})

    monkeypatch.setattr(jupiter, "decode_custody", first_closed)
    assert [m.symbol for m in parse_jupiter(1, FIXTURE["accounts"])] == ["BTC", "ETH"]
