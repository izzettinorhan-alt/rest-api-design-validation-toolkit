"""Bounded HTTP/2 frame, flow-credit and HPACK table teaching models.

No general HTTP/2 endpoint, HPACK bitstream codec or TLS implementation.
"""
from dataclasses import dataclass, field

MAX_WINDOW = (1 << 31) - 1
DEFAULT_WINDOW = 65535
DEFAULT_FRAME = 16384


@dataclass(frozen=True)
class Frame:
    kind: int
    flags: int
    stream: int
    payload: bytes

    def encode(self) -> bytes:
        if not 0 <= self.stream <= MAX_WINDOW:
            raise ValueError("invalid stream identifier")
        if len(self.payload) > DEFAULT_FRAME:
            raise ValueError("outside teaching frame limit")
        return (len(self.payload).to_bytes(3, "big")
                + bytes((self.kind, self.flags))
                + self.stream.to_bytes(4, "big") + self.payload)


def read_frame(data: bytes) -> tuple[Frame, int]:
    """Return one complete frame and its consumed byte count."""
    if len(data) < 9:
        raise EOFError("incomplete frame header")
    length = int.from_bytes(data[:3], "big")
    if length > DEFAULT_FRAME:
        raise ValueError("outside teaching frame limit")
    end = 9 + length
    if len(data) < end:
        raise EOFError("incomplete frame payload")
    stream = int.from_bytes(data[5:9], "big") & MAX_WINDOW
    return Frame(data[3], data[4], stream, data[9:end]), end


@dataclass
class Credit:
    connection: int = DEFAULT_WINDOW
    initial: int = DEFAULT_WINDOW
    streams: dict[int, int] = field(default_factory=dict)

    def open(self, stream: int) -> None:
        if not 0 < stream <= MAX_WINDOW or stream in self.streams:
            raise ValueError("invalid or reused stream")
        self.streams[stream] = self.initial

    def data(self, stream: int, size: int, end: bool = False) -> None:
        available = self.streams[stream]
        if not 0 <= size <= DEFAULT_FRAME:
            raise ValueError("invalid size")
        if size == 0 and end:
            return
        if size > min(available, self.connection):
            raise ValueError("insufficient credit")
        self.connection -= size
        self.streams[stream] -= size

    def update(self, stream: int, amount: int) -> None:
        if not 1 <= amount <= MAX_WINDOW:
            raise ValueError("invalid increment")
        previous = self.streams[stream] if stream else self.connection
        if previous + amount > MAX_WINDOW:
            raise ValueError("window overflow")
        if stream:
            self.streams[stream] += amount
        else:
            self.connection += amount

    def change_initial(self, size: int) -> None:
        if not 0 <= size <= MAX_WINDOW:
            raise ValueError("invalid initial window")
        delta = size - self.initial
        if any(value + delta > MAX_WINDOW
               for value in self.streams.values()):
            raise ValueError("window overflow")
        self.streams = {s: v + delta for s, v in self.streams.items()}
        self.initial = size


class DynamicTable:
    """HPACK eviction/accounting only; not an HPACK encoder or decoder."""
    def __init__(self, capacity: int):
        if capacity < 0:
            raise ValueError("negative capacity")
        self.capacity = capacity
        self.entries: list[tuple[bytes, bytes]] = []

    @staticmethod
    def cost(name: bytes, value: bytes) -> int:
        return len(name) + len(value) + 32

    @property
    def size(self) -> int:
        return sum(self.cost(*entry) for entry in self.entries)

    def resize(self, capacity: int) -> None:
        if capacity < 0:
            raise ValueError("negative capacity")
        self.capacity = capacity
        while self.size > capacity:
            self.entries.pop()

    def insert(self, name: bytes, value: bytes) -> None:
        cost = self.cost(name, value)
        while self.entries and self.size + cost > self.capacity:
            self.entries.pop()
        if cost <= self.capacity:
            self.entries.insert(0, (name, value))

    def lookup(self, index: int) -> tuple[bytes, bytes]:
        # RFC 7541 static table has 61 entries; we model only dynamic.
        pos = index - 62
        if not 0 <= pos < len(self.entries):
            raise ValueError("unavailable dynamic index")
        return self.entries[pos]
