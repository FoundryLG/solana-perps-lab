"""Minimal read-only Solana RPC call, standard library only."""
import json
import os
import struct
import time
from collections.abc import Callable
from http.client import HTTPException
from urllib.request import Request, urlopen

PUBLIC_RPC_URL = "https://api.mainnet-beta.solana.com"


def get_multiple_accounts(
    addresses: list[str],
    timeout_seconds: float = 10.0,
    data_slice: tuple[int, int] | None = None,
) -> tuple[int, list[dict | None]]:
    """Read several accounts at one slot: (slot, accounts in the order asked, None if missing).

    data_slice = (offset, length) returns only that part of every account's data.

    Set SOLANA_RPC_URL to use an RPC server other than the public one.
    """
    options = {"encoding": "base64", "commitment": "confirmed"}
    if data_slice:
        options["dataSlice"] = {"offset": data_slice[0], "length": data_slice[1]}
    body = {"jsonrpc": "2.0", "id": 1, "method": "getMultipleAccounts", "params": [addresses, options]}
    request = Request(
        os.environ.get("SOLANA_RPC_URL") or PUBLIC_RPC_URL,
        data=json.dumps(body).encode(),
        headers={"Content-Type": "application/json", "User-Agent": "perps-research-client"},
    )
    with urlopen(request, timeout=timeout_seconds) as response:
        reply = json.load(response)
    if "result" not in reply:
        raise ValueError(f"RPC error: {reply.get('error')}")
    result = reply["result"]
    if len(result["value"]) != len(addresses):
        raise ValueError("RPC returned the wrong number of accounts")
    return result["context"]["slot"], result["value"]


class WaitingToRetry(RuntimeError):
    """Raised instead of calling the server again too soon after a failure."""


class Backoff:
    """Stops repeated calls to a failing server: wait base, 2 x base, 4 x base ... seconds.

    Shared by everyone using this process, so many viewers cannot multiply the retries.
    """

    def __init__(self, base_seconds: float, longest_seconds: float = 30.0, clock=time.monotonic):
        self.base, self.longest, self.clock = base_seconds, longest_seconds, clock
        self.failures, self.retry_at = 0, 0.0

    def run(self, call: Callable):
        if self.clock() < self.retry_at:
            raise WaitingToRetry("the server failed a moment ago; waiting before trying again")
        try:
            try:
                result = call()
            except (HTTPException, struct.error) as problem:  # cut-off reply, malformed account
                raise ValueError(f"unusable reply: {problem!r}") from problem
        except (OSError, ValueError, RuntimeError):
            self.failures += 1
            wait = min(self.base * 2 ** (self.failures - 1), self.longest)
            self.retry_at = self.clock() + wait
            raise
        self.failures, self.retry_at = 0, 0.0
        return result

