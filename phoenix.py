"""Read Phoenix perpetuals order books and market state from Solana accounts.

Read-only, standard library only, so it runs anywhere Python does. No Streamlit code.
No Phoenix API or website is used: everything comes from accounts on the blockchain.

Account layouts follow Phoenix's MIT-licensed decoder, https://github.com/Ellipsis-Labs/rise-public
(rust/accounts), and are checked against it in tests/test_phoenix.py. Prices are converted
to USD per base unit and quantities to base units (for example SOL).
"""
import base64
import functools
import hashlib
import struct
from dataclasses import dataclass
from datetime import UTC, datetime

from funding import FundingState, projected_usd_per_unit_per_hour
from rpc import get_multiple_accounts
from venues import Book, Level, MarketState

PROGRAM = "EtrnLzgbS7nMMy5fbD42kXiUzGg8XQzJ972Xtk1cjWih"
GLOBAL_CONFIG = "2zskx2iyCvb6Stg7RBZkt1f6MrF4dpYtMG3yMvKwqtUZ"

# Layout constants, in bytes
CONFIG_MAP_KEY = 360  # perp_asset_map_key in the global configuration
CONFIG_QUOTE_DECIMALS = 505
MAP_HEADER = 48
MAP_ENTRY = 1584
MAP_ENTRIES_FETCHED = 300  # the map has room for 1024 assets; about 115 are used
ENTRY_MARKET_KEY = 16 + 888 + 16  # symbol, oracle price, padding -> static market parameters
ENTRY_FUNDING = ENTRY_MARKET_KEY + 48 + 64 + 200 + 64  # then risk parameters
BOOK_HEADER = 5504
LIST_HEADER = 16
ALLOCATOR_HEADER = 16
NODE_PREFIX = 8
NODE_STRIDE = 72
BOOK_CAPACITY = 8192
TREE_BYTES = LIST_HEADER + ALLOCATOR_HEADER + NODE_STRIDE * BOOK_CAPACITY
SPLINE_HEADER = 112
SPLINE_REGIONS = 10
REGION = struct.Struct("<QQIIQIIQ")
SPLINE_FIXED = struct.Struct("<32sB7xQ16xQQQQQQQ")  # 32+1+7+8+16+7*8 = 120 bytes
SPLINE_TAIL = struct.Struct("<QQIIII")  # sequence numbers, flags, limits
SPLINE_WIDTHS = struct.Struct("<QQ")
SPLINE_SIZE = 1336
UNLIMITED_LOTS = 2**32 - 1  # per side and spline; the cap the reference decoder uses
U64_MAX = 2**64 - 1

BASE58 = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz"
P = 2**255 - 19
D = -121665 * pow(121666, -1, P) % P


def b58encode(data: bytes) -> str:
    number, text = int.from_bytes(data, "big"), ""
    while number:
        number, rest = divmod(number, 58)
        text = BASE58[rest] + text
    return "1" * (len(data) - len(data.lstrip(b"\0"))) + text


def b58decode(text: str) -> bytes:
    number = 0
    for char in text:
        number = number * 58 + BASE58.index(char)
    body = number.to_bytes((number.bit_length() + 7) // 8, "big")
    return b"\0" * (len(text) - len(text.lstrip("1"))) + body


def _on_ed25519_curve(point: bytes) -> bool:
    """True if these 32 bytes are a valid ed25519 public key (so not a program address)."""
    y = int.from_bytes(point, "little")
    sign, y = y >> 255, y & (2**255 - 1)
    if y >= P:
        return False
    u, v = (y * y - 1) % P, (D * y * y + 1) % P
    x2 = u * pow(v, -1, P) % P
    if x2 == 0:
        return sign == 0
    return pow(x2, (P - 1) // 2, P) == 1


def find_program_address(seeds: list[bytes], program: str) -> str:
    """Solana's program derived address: the first bump from 255 down that is off the curve."""
    for bump in range(255, -1, -1):
        digest = hashlib.sha256(
            b"".join(seeds) + bytes([bump]) + b58decode(program) + b"ProgramDerivedAddress"
        ).digest()
        if not _on_ed25519_curve(digest):
            return b58encode(digest)
    raise ValueError("no program address found")


@dataclass(frozen=True)
class MarketInfo:
    """Fixed facts about one market, plus the funding running total when it was read."""

    symbol: str
    market_address: str
    spline_address: str
    tick_size: int  # quote lots per base lot per tick
    base_lot_decimals: int
    funding: FundingState
    map_address: str = ""
    map_offset: int = 0  # where this market's entry starts in the asset map


def _expect(data: bytes, size: int, name: str) -> None:
    if len(data) < size:
        raise ValueError(f"{name} account is too short")


def decode_config(data: bytes) -> tuple[str, int]:
    """(address of the market list, quote token decimals) from the global configuration."""
    _expect(data, CONFIG_QUOTE_DECIMALS + 1, "configuration")
    return b58encode(data[CONFIG_MAP_KEY : CONFIG_MAP_KEY + 32]), data[CONFIG_QUOTE_DECIMALS]


def decode_funding(entry: bytes) -> FundingState:
    """The funding accumulator inside one asset map entry (MAP_ENTRY bytes)."""
    if len(entry) < MAP_ENTRY:
        raise ValueError("asset map entry is too short")
    start = ENTRY_FUNDING
    accumulated = int.from_bytes(entry[start : start + 16], "little", signed=True)
    last_diff = int.from_bytes(entry[start + 16 : start + 32], "little", signed=True)
    cumulative, started, updated, interval, period, max_rate = struct.unpack_from(
        "<qqqqqq", entry, start + 32
    )
    divisor, center, radius = struct.unpack_from("<BHH", entry, start + 81)
    remainder = struct.unpack_from("<q", entry, start + 88)[0]
    return FundingState(
        accumulated, last_diff, cumulative, started, updated, interval, period, max_rate,
        divisor, center, radius, remainder,
    )


def decode_asset_map(data: bytes, map_address: str = "") -> dict[str, MarketInfo]:
    """Every perpetual market listed in the asset map (possibly only its first part)."""
    _expect(data, MAP_HEADER, "asset map")
    slots_used = struct.unpack_from("<I", data, 32)[0]
    if MAP_HEADER + slots_used * MAP_ENTRY > len(data):
        raise ValueError("asset map was cut off before its last market")
    markets = {}
    for index in range(slots_used):
        start = MAP_HEADER + index * MAP_ENTRY
        if data[start + MAP_ENTRY - 1] != 0:  # 0 marks a perpetual market, 1 a spot asset
            continue
        symbol = data[start : start + 16].split(b"\0")[0].decode("ascii")
        if not symbol:
            continue
        key = start + ENTRY_MARKET_KEY
        market = data[key : key + 32]
        tick_size, _, decimals = struct.unpack_from("<QHb", data, key + 32)
        markets[symbol] = MarketInfo(
            symbol,
            b58encode(market),
            find_program_address([b"spline", market], PROGRAM),
            tick_size,
            decimals,
            decode_funding(data[start : start + MAP_ENTRY]),
            map_address,
            start,
        )
    return markets


def _read_tree(data: bytes, tree_start: int, slot: int) -> dict[int, int]:
    """Resting orders of one side as {price in ticks: lots}, skipping expired orders."""
    head = struct.unpack_from("<I", data, tree_start)[0]
    length = struct.unpack_from("<Q", data, tree_start + LIST_HEADER)[0]
    if length > BOOK_CAPACITY:
        raise ValueError("order book list is longer than its capacity")
    nodes = tree_start + LIST_HEADER + ALLOCATOR_HEADER
    levels, current = {}, head
    for _ in range(length if head else 0):
        if not 1 <= current <= BOOK_CAPACITY:
            raise ValueError("order book node index is out of range")
        node = nodes + (current - 1) * NODE_STRIDE
        price, _sequence = struct.unpack_from("<QQ", data, node + NODE_PREFIX)
        order = node + NODE_PREFIX + 16
        remaining = struct.unpack_from("<Q", data, order + 16)[0]
        expires_after = struct.unpack_from("<I", data, order + 28)[0]
        initial_slot = struct.unpack_from("<Q", data, order + 32)[0]
        if not expires_after or min(initial_slot + expires_after, U64_MAX) >= slot:
            levels[price] = levels.get(price, 0) + remaining
        current = struct.unpack_from("<I", data, node + 4)[0]
    return levels


def _spline_levels(
    data: bytes, slot: int
) -> tuple[dict[int, int], dict[int, int]]:
    """Spline quotes as ({bid ticks: lots}, {ask ticks: lots}).

    Trader risk limits are NOT applied (each spline side is capped only at UNLIMITED_LOTS),
    so these quantities are an upper bound.
    """
    count = struct.unpack_from("<I", data, 72)[0]
    _expect(data, SPLINE_HEADER + count * SPLINE_SIZE, "spline")
    sides = ({}, {})
    for number in range(count):
        base = SPLINE_HEADER + number * SPLINE_SIZE
        # trader, active flag, mid price, slot of the last update, first and last region of each
        # side (bid_from, ask_from, bid_to, ask_to; the two filled amounts are not needed)
        (_, active, mid, user_slot, bid_from, ask_from, _, _, bid_to, ask_to) = (
            SPLINE_FIXED.unpack_from(data, base)
        )
        regions_at = base + SPLINE_FIXED.size
        widths = SPLINE_WIDTHS.unpack_from(
            data, regions_at + 2 * SPLINE_REGIONS * REGION.size + SPLINE_TAIL.size
        )
        if not active or mid == 0:
            continue
        for side, (first, last, width) in enumerate(
            ((bid_from, bid_to, widths[0]), (ask_from, ask_to, widths[1]))
        ):
            start = regions_at + side * SPLINE_REGIONS * REGION.size
            regions = [
                REGION.unpack_from(data, start + i * REGION.size) for i in range(SPLINE_REGIONS)
            ]
            _add_spline_side(sides[side], regions[first:last] if first < last <= 10 else [],
                             mid, width, user_slot, slot, side == 0)
    return sides


def _add_spline_side(levels, regions, mid, width, user_slot, slot, is_bid) -> None:
    lots_left = UNLIMITED_LOTS
    for start, end, density, _hidden, total, filled, _hidden_filled, lifespan in regions:
        if min(lifespan + user_slot, U64_MAX) < slot or filled >= total or density == 0:
            continue
        to_consume, tick, end_tick = filled, start + width, end + width
        while tick < end_tick and lots_left > 0:
            if to_consume >= density:
                to_consume -= density
                tick += 1
                continue
            available = density - to_consume
            to_consume = 0
            if available > 0:
                take = min(available, lots_left)
                price = max(mid - tick, 0) if is_bid else mid + tick
                levels[price] = levels.get(price, 0) + take
                lots_left -= take
            tick += 1


def decode_book(
    market: bytes, splines: bytes, info: MarketInfo, quote_decimals: int, slot: int, time_utc
) -> tuple[Book, float]:
    """Combine resting orders and spline quotes into one book. Also returns the taker fee."""
    _expect(market, BOOK_HEADER + 2 * TREE_BYTES, "market")
    base_units_per_lot = 10.0 ** -info.base_lot_decimals
    usd_per_tick = info.tick_size * 10.0**-quote_decimals / base_units_per_lot
    resting = (
        _read_tree(market, BOOK_HEADER, slot),
        _read_tree(market, BOOK_HEADER + TREE_BYTES, slot),
    )
    spline = _spline_levels(splines, slot)
    sides = []
    for index in range(2):
        rows = []
        for ticks in sorted(set(resting[index]) | set(spline[index]), reverse=index == 0):
            fifo, quoted = resting[index].get(ticks, 0), spline[index].get(ticks, 0)
            if fifo + quoted:
                rows.append(
                    Level(
                        round(ticks * usd_per_tick, 10),
                        fifo * base_units_per_lot,
                        quoted * base_units_per_lot,
                    )
                )
        sides.append(rows)
    taker_fee = struct.unpack_from("<I", market, 96)[0] / 1_000_000
    book = Book("phoenix", info.symbol, sides[0], sides[1], slot, time_utc, round(usd_per_tick, 10))
    return book, taker_fee


def _account_bytes(account: dict | None, what: str) -> bytes:
    if account is None or account["owner"] != PROGRAM:
        raise ValueError(f"{what} is missing or not owned by Phoenix")
    return base64.b64decode(account["data"][0])


def read_market_list(timeout_seconds: float = 20.0) -> tuple[dict[str, MarketInfo], int, int]:
    """Read all markets: (markets, quote decimals, slot). About 0.5 MB."""
    _, [config] = get_multiple_accounts([GLOBAL_CONFIG], timeout_seconds)
    map_address, quote_decimals = decode_config(_account_bytes(config, "configuration"))
    slice_ = (0, MAP_HEADER + MAP_ENTRIES_FETCHED * MAP_ENTRY)
    slot, [asset_map] = get_multiple_accounts([map_address], timeout_seconds, slice_)
    markets = decode_asset_map(_account_bytes(asset_map, "asset map"), map_address)
    return markets, quote_decimals, slot


@functools.lru_cache(maxsize=1)
def _market_list() -> tuple[dict[str, MarketInfo], int]:
    """Markets and quote decimals, read once per run: addresses and tick sizes do not change."""
    markets, quote_decimals, _ = read_market_list()
    return markets, quote_decimals


def fetch_book(symbol: str, timeout_seconds: float = 10.0) -> tuple[Book, float]:
    """Live book of one market (about 1.6 MB downloaded) and its taker fee."""
    markets, quote_decimals = _market_list()
    if symbol not in markets:
        raise ValueError(f"Phoenix has no {symbol} market")
    info = markets[symbol]
    slot, [market, splines] = get_multiple_accounts(
        [info.market_address, info.spline_address], timeout_seconds
    )
    return decode_book(
        _account_bytes(market, f"{symbol} market"),
        _account_bytes(splines, f"{symbol} splines"),
        info,
        quote_decimals,
        slot,
        datetime.now(UTC),
    )


def fetch_market_states(taker_fees: dict[str, float]) -> list[MarketState]:
    """Funding running totals now, for the markets in taker_fees ({symbol: fee fraction}).

    The fee comes from a book reading (fetch_book), because it is stored in the market account.
    """
    markets, quote_decimals, slot = read_market_list()
    now = datetime.now(UTC)
    return [
        market_state(markets[symbol], quote_decimals, slot, fee, now)
        for symbol, fee in taker_fees.items()
    ]


def market_state(info: MarketInfo, quote_decimals: int, slot, taker_fee, time_utc) -> MarketState:
    usd_per_unit = 10.0**-quote_decimals / 10.0**-info.base_lot_decimals  # quote lot per base lot
    funding = info.funding
    return MarketState(
        "phoenix",
        info.symbol,
        slot,
        time_utc,
        taker_fee,
        funding.cumulative * usd_per_unit,
        funding.interval_seconds,
        datetime.fromtimestamp(funding.start_timestamp, UTC),
        datetime.fromtimestamp(funding.last_update_timestamp, UTC),
    )


def fetch_funding(symbol: str, index_price_usd: float, timeout_seconds: float = 10.0) -> float:
    """Projected funding per base unit per hour in USD (positive: longs pay).

    Reads only this market's entry of the asset map (1.6 KB). index_price_usd, such as the
    middle of the book, only scales the funding band.
    """
    markets, quote_decimals = _market_list()
    info = markets[symbol]
    _, [entry] = get_multiple_accounts(
        [info.map_address], timeout_seconds, (info.map_offset, MAP_ENTRY)
    )
    data = _account_bytes(entry, "asset map")
    if data[:16].split(b"\0")[0].decode("ascii", "replace") != symbol:
        _market_list.cache_clear()  # the list was reordered: look the market up again
        raise ValueError("the asset map changed; try again")
    return projected_usd_per_unit_per_hour(
        decode_funding(data), index_price_usd, quote_decimals, info.base_lot_decimals
    )
