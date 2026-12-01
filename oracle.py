"""Live SOL/USD price from Pyth price accounts on Solana.

Read-only, standard library only, so it runs anywhere Python does. No Streamlit code.

Pyth keeps the latest price in an account on the blockchain. Two push-feed programs each
have one for SOL/USD; both are read and the newest price is used.
Account layout and program IDs: https://github.com/pyth-network/pyth-crosschain
(target_chains/solana/pyth_solana_receiver_sdk and programs/pyth-push-oracle).
"""
import base64
import json
import os
import struct
from dataclasses import dataclass
from datetime import UTC, datetime
from urllib.request import Request, urlopen

PUBLIC_RPC_URL = "https://api.mainnet-beta.solana.com"
SOL_USD_FEED_ID = bytes.fromhex("ef0d8b6fda2ceba41da15d4095d1da392a0d2f8ed0c6c7bc0f4cfac8c280b56d")
# Shard 0 price account of each push oracle program -> the program that must own it
SOL_USD_ACCOUNTS = {
    "7UVimffxr9ow1uXYxsr4LHAcV58mLzhmwaeKvJ1pjLiE": "rec5EKMGg6MxZYaMdyBfgwp4d5rB9T1VQH5pJv5LtFJ",
    "7AviUf9nL62mcxNbQGKm4nKDQnPjswo6c5MX4D57HmyE": "rec2HHDDnjLfj4kE7VyEtFA1HPGQLK33259532cRyHp",
}
DISCRIMINATOR = bytes.fromhex("22f123639d7ef4cd")  # sha256("account:PriceUpdateV2")[:8]
FULLY_VERIFIED = 1
# discriminator, write authority, verification level, feed id, price, confidence,
# exponent, publish time (little-endian, no padding)
LAYOUT = struct.Struct("<8s32sB32sqQiq")


@dataclass(frozen=True)
class OraclePrice:
    price: float  # USD per SOL
    confidence: float  # Pyth's uncertainty band, USD per SOL (plus or minus)
    publish_time_utc: datetime

    def age_seconds(self, now: datetime) -> float:
        return (now - self.publish_time_utc).total_seconds()


def parse_price_update(data: bytes, feed_id: bytes = SOL_USD_FEED_ID) -> OraclePrice:
    """Decode a PriceUpdateV2 account. Accepts only fully verified updates of feed_id."""
    if len(data) < LAYOUT.size:
        raise ValueError("price account is too short")
    kind, _, level, found, price, confidence, exponent, published = LAYOUT.unpack_from(data)
    if kind != DISCRIMINATOR:
        raise ValueError("not a Pyth price update account")
    if level != FULLY_VERIFIED:
        raise ValueError("price update is not fully verified")
    if found != feed_id:
        raise ValueError("price account holds a different feed")
    if price <= 0:
        raise ValueError("price is not positive")
    scale = 10.0**exponent
    return OraclePrice(price * scale, confidence * scale, datetime.fromtimestamp(published, UTC))


def newest_price(accounts: list[dict | None]) -> OraclePrice:
    """Newest valid price among getMultipleAccounts results, ordered as SOL_USD_ACCOUNTS."""
    prices, problems = [], []
    for account, owner in zip(accounts, SOL_USD_ACCOUNTS.values()):
        try:
            if account is None or account["owner"] != owner:
                raise ValueError("price account is missing or has the wrong owner")
            prices.append(parse_price_update(base64.b64decode(account["data"][0])))
        except ValueError as problem:
            problems.append(str(problem))
    if not prices:
        raise ValueError("no usable SOL price: " + "; ".join(problems))
    return max(prices, key=lambda p: p.publish_time_utc)


def fetch_sol_price(timeout_seconds: float = 10.0) -> OraclePrice:
    """Read the current price. Set SOLANA_RPC_URL to use another RPC server."""
    body = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "getMultipleAccounts",
        "params": [list(SOL_USD_ACCOUNTS), {"encoding": "base64", "commitment": "confirmed"}],
    }
    request = Request(
        os.environ.get("SOLANA_RPC_URL") or PUBLIC_RPC_URL,
        data=json.dumps(body).encode(),
        headers={"Content-Type": "application/json", "User-Agent": "perps-research-client"},
    )
    with urlopen(request, timeout=timeout_seconds) as response:
        reply = json.load(response)
    if "result" not in reply:
        raise ValueError(f"RPC error: {reply.get('error')}")
    return newest_price(reply["result"]["value"])
