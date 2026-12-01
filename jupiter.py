"""Read Jupiter Perps settings from its custody accounts on Solana.

Read-only, standard library only, so it runs anywhere Python does. No Streamlit code.
Units after conversion: USD, fees in basis points, borrow rates as fractions per hour.

The field order is Jupiter's account layout (Anchor IDL), which the program publishes
on-chain. Field meanings: https://developers.jup.ag/docs/perps/custody-account
"""
import base64
import hashlib
import struct
from dataclasses import dataclass
from datetime import UTC, datetime

from pricing import (
    HOURS_PER_YEAR,
    JupiterFeeParams,
    current_imbalance,
    jump_rate_yearly,
    utilization,
)
from rpc import get_multiple_accounts

PROGRAM = "PERPHjGBqRHArX4DySjwM6UJHiR3sWAatqfdBS2qQJu"
# https://docs.jup.ag/user-docs/trade/perps/technical-reference
CUSTODIES = {
    "SOL": "7xS2gz2bTp3fwCC7knJvUWTEU9Tycczu6VhJYKgi1wdz",
    "BTC": "5Pv3gM9JrFFH883SWAhvJC9RPYmo8UNxuFtv5bMMALkm",
    "ETH": "AQCGyheWPLeo6Qp9WpYS9m3Qj479t7R636N9ey1rEjEn",
    "USDC": "G18jKKXQwBbrHeiK3C9MRXhkHsLHf7XgCSisykV46EZa",  # lent to short positions
}
CLOCK = "SysvarC1ock11111111111111111111111111111111"  # Solana's own time
DISCRIMINATOR = hashlib.sha256(b"account:Custody").digest()[:8]
# The stored debt has nine extra decimal places (DEBT_POWER in the example code Jupiter's
# docs link to: github.com/julianfssen/jupiter-perps-anchor-idl-parsing)
DEBT_SCALE = 1_000_000_000
RATE_SCALE = 1_000_000_000  # target utilization 800000000 means 0.8

# (name, struct format) in account order; a name of None marks fields we do not use
FIELDS = (
    (None, "8s32s32s32sB?"),  # discriminator, pool, mint, token account, decimals, is stable
    (None, "32sBQI"),  # oracle settings
    ("impact_scalar", "Q"),
    (None, "5Q"),  # other pricing settings
    (None, "3?"),
    ("allow_open", "?"),
    (None, "3?"),
    (None, "Q"),  # target weight
    (None, "Q"),  # fees held
    ("owned", "Q"),
    ("locked", "Q"),
    (None, "3Q"),
    (None, "16sq"),  # cumulative interest, last update
    ("hourly_funding_dbps", "Q"),
    (None, "2B"),
    ("open_fee_bps", "Q"),
    ("close_fee_bps", "Q"),
    ("max_position_millionths", "Q"),
    (None, "32s"),
    ("min_rate_bps", "Q"),
    ("max_rate_bps", "Q"),
    ("target_rate_bps", "Q"),
    ("target_utilization", "Q"),
    (None, "32s"),
    ("buckets", "60q"),
    ("buckets_updated", "q"),
    ("fee_factor", "Q"),
    ("exponent", "f"),
    ("threshold_millionths", "Q"),
    ("max_fee_bps", "Q"),
    (None, "5Q"),  # lending settings
    (None, "16sqQ"),  # lending interest state
    ("debt", "16s"),
    ("interest_accrued", "16s"),
)


@dataclass(frozen=True)
class JupiterMarket:
    """What is needed to price a trade and a holding period on one Jupiter market."""

    symbol: str
    slot: int
    time_utc: datetime  # Solana's clock at that slot
    params: JupiterFeeParams
    imbalance_usd: float  # net long-minus-short flow of the past 60 seconds
    max_position_usd: float
    long_utilization: float
    long_borrow_hourly: float  # fraction of position size per hour
    short_utilization: float
    short_borrow_hourly: float


def decode_custody(data: bytes) -> dict:
    """The fields of a custody account that this app uses, as stored."""
    if data[:8] != DISCRIMINATOR:
        raise ValueError("not a Jupiter custody account")
    values, offset = {}, 0
    for name, layout in FIELDS:
        part = struct.Struct("<" + layout)
        if offset + part.size > len(data):
            raise ValueError("custody account is too short")
        found = part.unpack_from(data, offset)
        offset += part.size
        if name == "buckets":
            values[name] = list(found)
        elif name in ("debt", "interest_accrued"):
            values[name] = int.from_bytes(found[0], "little")
        elif name:
            values[name] = found[0]
    return values


def _borrow(custody: dict) -> tuple[float, float]:
    """(utilization, borrow rate per hour as a fraction) of one custody."""
    if custody["hourly_funding_dbps"]:
        raise ValueError("this custody no longer uses the jump-rate borrow curve")
    owed = max(custody["debt"] - custody["interest_accrued"], 0) / DEBT_SCALE
    used = utilization(custody["owned"], custody["locked"], owed)
    yearly = jump_rate_yearly(
        used,
        custody["min_rate_bps"] / 10_000,
        custody["target_rate_bps"] / 10_000,
        custody["max_rate_bps"] / 10_000,
        custody["target_utilization"] / RATE_SCALE,
    )
    return used, yearly / HOURS_PER_YEAR


def parse_jupiter(slot: int, accounts: list[dict | None]) -> list[JupiterMarket]:
    """Convert getMultipleAccounts results, ordered as CUSTODIES followed by CLOCK."""
    *custody_accounts, clock = accounts
    if clock is None:
        raise ValueError("Solana clock account is missing")
    # Clock layout: slot, epoch start, epoch, leader schedule epoch, unix timestamp
    now = struct.unpack_from("<q", base64.b64decode(clock["data"][0]), 32)[0]
    custodies = {}
    for symbol, account in zip(CUSTODIES, custody_accounts, strict=True):
        if account is None or account["owner"] != PROGRAM:
            raise ValueError(f"{symbol} custody is missing or not owned by Jupiter Perps")
        custodies[symbol] = decode_custody(base64.b64decode(account["data"][0]))

    short_used, short_rate = _borrow(custodies.pop("USDC"))
    markets = []
    for symbol, custody in custodies.items():
        if not custody["allow_open"]:
            raise ValueError(f"Jupiter is not accepting new {symbol} positions")
        long_used, long_rate = _borrow(custody)
        params = JupiterFeeParams(
            custody["open_fee_bps"],
            custody["close_fee_bps"],
            custody["impact_scalar"],
            custody["threshold_millionths"] / 1_000_000,
            custody["fee_factor"],
            round(custody["exponent"], 6),  # stored with 32-bit precision
            custody["max_fee_bps"],
        )
        markets.append(
            JupiterMarket(
                symbol,
                slot,
                datetime.fromtimestamp(now, UTC),
                params,
                current_imbalance(custody["buckets"], custody["buckets_updated"], now),
                custody["max_position_millionths"] / 1_000_000,
                long_used,
                long_rate,
                short_used,
                short_rate,
            )
        )
    return markets


def fetch_jupiter(timeout_seconds: float = 10.0) -> list[JupiterMarket]:
    """All three markets in one request."""
    slot, accounts = get_multiple_accounts([*CUSTODIES.values(), CLOCK], timeout_seconds)
    return parse_jupiter(slot, accounts)
