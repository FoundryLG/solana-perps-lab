"""Checks for the combined live reading and the retry gate. No network is used."""
import base64
import json
import struct
from datetime import UTC, datetime
from http.client import IncompleteRead
from pathlib import Path

import pytest

import live
import oracle
from rpc import Backoff, WaitingToRetry

FIXTURE = json.loads((Path(__file__).parent / "fixtures" / "jupiter_accounts_2026-12-01.json").read_text())


def price_account(owner, price=15_025_000_000, published=1_767_614_400):
    import struct

    data = b"".join([oracle.DISCRIMINATOR, bytes(32), b"\x01", oracle.SOL_USD_FEED_ID,
                     struct.pack("<qQiq", price, 2_000_000, -8, published), bytes(33)])
    return {"owner": owner, "data": [base64.b64encode(data).decode(), "base64"]}


def asked(monkeypatch, jupiter_accounts, prices):
    calls = []

    def fake(addresses, *args):
        calls.append(addresses)
        return FIXTURE["slot"], [*jupiter_accounts, *prices]

    monkeypatch.setattr(live, "get_multiple_accounts", fake)
    return calls


def test_one_request_returns_price_and_all_jupiter_markets(monkeypatch):
    prices = [price_account(owner) for owner in oracle.SOL_USD_ACCOUNTS.values()]
    calls = asked(monkeypatch, FIXTURE["accounts"], prices)
    result = live._read_context()
    assert len(calls) == 1 and len(calls[0]) == 5 + 2
    assert result.price.price == pytest.approx(150.25)
    assert sorted(result.jupiter) == ["BTC", "ETH", "SOL"] and result.problems == []


def test_a_bad_part_does_not_hide_the_good_part(monkeypatch):
    broken = [{**FIXTURE["accounts"][0], "owner": "someone else"}, *FIXTURE["accounts"][1:]]
    prices = [price_account(owner) for owner in oracle.SOL_USD_ACCOUNTS.values()]
    asked(monkeypatch, broken, prices)
    result = live._read_context()
    assert result.jupiter is None and result.price is not None
    assert result.problems and result.problems[0].startswith("Jupiter")

    asked(monkeypatch, FIXTURE["accounts"], [None, None])
    result = live._read_context()
    assert result.price is None and result.jupiter is not None


def test_backoff_waits_then_doubles_then_resets():
    now = [100.0]
    gate = Backoff(base_seconds=2, longest_seconds=5, clock=lambda: now[0])
    calls = []

    def failing():
        calls.append(1)
        raise OSError("down")

    with pytest.raises(OSError):
        gate.run(failing)  # first failure: wait 2 s
    with pytest.raises(WaitingToRetry):
        gate.run(failing)
    assert len(calls) == 1  # the server was not called again

    now[0] += 2.1
    with pytest.raises(OSError):
        gate.run(failing)  # second failure: wait 4 s
    now[0] += 3.9
    with pytest.raises(WaitingToRetry):
        gate.run(failing)
    now[0] += 0.2
    assert gate.run(lambda: "back") == "back"
    with pytest.raises(OSError):
        gate.run(failing)  # waiting time starts again at 2 s
    now[0] += 2.1
    assert gate.run(lambda: "ok") == "ok"


def test_backoff_is_capped():
    now = [0.0]
    gate = Backoff(base_seconds=2, longest_seconds=5, clock=lambda: now[0])
    for _ in range(6):
        now[0] += 100
        with pytest.raises(OSError):
            gate.run(lambda: (_ for _ in ()).throw(OSError("down")))
    assert gate.retry_at - now[0] == 5


@pytest.mark.parametrize("error", [IncompleteRead(b""), struct.error("short account")])
def test_unusable_replies_count_as_failed_reads(error):
    def broken():
        raise error

    with pytest.raises(ValueError):
        Backoff(base_seconds=1).run(broken)
