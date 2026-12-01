"""Minimal read-only Solana RPC call, standard library only."""
import json
import os
from urllib.request import Request, urlopen

PUBLIC_RPC_URL = "https://api.mainnet-beta.solana.com"


def get_multiple_accounts(
    addresses: list[str], timeout_seconds: float = 10.0
) -> tuple[int, list[dict | None]]:
    """Read several accounts at one slot: (slot, accounts in the order asked, None if missing).

    Set SOLANA_RPC_URL to use an RPC server other than the public one.
    """
    body = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "getMultipleAccounts",
        "params": [addresses, {"encoding": "base64", "commitment": "confirmed"}],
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
    result = reply["result"]
    if len(result["value"]) != len(addresses):
        raise ValueError("RPC returned the wrong number of accounts")
    return result["context"]["slot"], result["value"]
