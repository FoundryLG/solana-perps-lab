"""Checks for the price account decoder. Account bytes are made up; no network is used.

The field order follows PriceUpdateV2 and PriceFeedMessage in Pyth's open-source SDK.
"""
import base64
import struct
from datetime import UTC, datetime

import pytest

from oracle import (
    DISCRIMINATOR,
    SOL_USD_ACCOUNTS,
    SOL_USD_FEED_ID,
    newest_price,
    parse_price_update,
)

PUBLISHED = 1_767_614_400  # 2026-01-05 12:00:00 UTC


def account_bytes(price=15_025_000_000, level=1, feed=SOL_USD_FEED_ID, published=PUBLISHED,
                  kind=DISCRIMINATOR):
    # Built field by field, independently of the decoder's format string
    return b"".join(
        [
            kind,
            bytes(32),  # write authority
            bytes([level]),
            feed,
            struct.pack("<q", price),
            struct.pack("<Q", 2_000_000),  # confidence
            struct.pack("<i", -8),  # exponent
            struct.pack("<q", published),
            bytes(33),  # previous publish time, averages, posted slot
        ]
    )


def rpc_account(owner, **fields):
    return {"owner": owner, "data": [base64.b64encode(account_bytes(**fields)).decode(), "base64"]}


def test_price_is_scaled_by_the_exponent():
    # By hand: 15,025,000,000 x 10^-8 = 150.25
    result = parse_price_update(account_bytes())
    assert result.price == pytest.approx(150.25)
    assert result.confidence == pytest.approx(0.02)
    assert result.publish_time_utc == datetime(2026, 1, 5, 12, tzinfo=UTC)


@pytest.mark.parametrize(
    "data",
    [
        account_bytes()[:60],
        account_bytes(kind=bytes(8)),
        account_bytes(level=0),  # partly verified
        account_bytes(feed=bytes(32)),  # another asset
        account_bytes(price=0),
    ],
)
def test_rejects_unusable_account(data):
    with pytest.raises(ValueError):
        parse_price_update(data)


def test_uses_the_newest_of_the_accounts():
    first, second = SOL_USD_ACCOUNTS.values()
    accounts = [
        rpc_account(first, price=1_00000000, published=PUBLISHED),
        rpc_account(second, price=2_00000000, published=PUBLISHED + 30),
    ]
    assert newest_price(accounts).price == pytest.approx(2.0)


def test_skips_an_account_with_the_wrong_owner():
    first = next(iter(SOL_USD_ACCOUNTS.values()))
    accounts = [rpc_account(first), rpc_account("someone else", published=PUBLISHED + 30)]
    assert newest_price(accounts).publish_time_utc.timestamp() == PUBLISHED


def test_fails_when_no_account_is_usable():
    with pytest.raises(ValueError):
        newest_price([None, None])
