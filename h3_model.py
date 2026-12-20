"""Restricted QUIC integer, HTTP/3 frame and policy teaching models.

No QUIC transport, encryption, QPACK codec, packet parser or HTTP/3 server.
"""
from dataclasses import dataclass, field

LIMIT = (1 << 62) - 1
MAX_PAYLOAD = 65536


def encode_varint(n: int) -> bytes:
    if not 0 <= n <= LIMIT:
        raise ValueError("outside QUIC integer range")
    for prefix, width in enumerate((1, 2, 4, 8)):
        if n < 1 << (width * 8 - 2):
            return (n | (prefix << (width * 8 - 2))).to_bytes(width, "big")
    raise AssertionError("unreachable")


def decode_varint(data: bytes, offset: int = 0) -> tuple[int, int]:
    if not 0 <= offset <= len(data):
        raise ValueError("invalid offset")
    if offset == len(data):
        raise EOFError("missing integer")
    width = 1 << (data[offset] >> 6)
    end = offset + width
    if end > len(data):
        raise EOFError("truncated integer")
    value = int.from_bytes(data[offset:end], "big")
    return value & ((1 << (width * 8 - 2)) - 1), end


def encode_frame(kind: int, payload: bytes) -> bytes:
    if len(payload) > MAX_PAYLOAD:
        raise ValueError("outside teaching limit")
    return encode_varint(kind) + encode_varint(len(payload)) + payload


def decode_frame(data: bytes, offset: int = 0) -> tuple[int, bytes, int]:
    kind, pos = decode_varint(data, offset)
    length, pos = decode_varint(data, pos)
    if length > MAX_PAYLOAD:
        raise ValueError("outside teaching limit")
    end = pos + length
    if end > len(data):
        raise EOFError("truncated frame")
    return kind, data[pos:end], end


def stream_kind(stream: int) -> tuple[str, str]:
    if not 0 <= stream <= LIMIT:
        raise ValueError("invalid stream identifier")
    return ("server" if stream & 1 else "client",
            "unidirectional" if stream & 2 else "bidirectional")


def request_not_processed(stream: int, goaway: int) -> bool:
    """HTTP/3 server GOAWAY threshold; only client bidirectional IDs."""
    if (stream_kind(stream) != ("client", "bidirectional")
            or stream_kind(goaway) != ("client", "bidirectional")):
        raise ValueError("invalid request stream or server GOAWAY ID")
    return stream >= goaway


@dataclass
class Dependencies:
    """QPACK required insert count availability, not index decoding."""
    blocked_limit: int
    received: int = 0
    blocked: dict[int, int] = field(default_factory=dict)

    def __post_init__(self):
        if self.blocked_limit < 0:
            raise ValueError("negative blocked-stream limit")

    def section(self, stream: int, required: int) -> bool:
        if stream < 0 or required < 0 or stream in self.blocked:
            raise ValueError("invalid or pending section")
        if required <= self.received:
            return True
        if len(self.blocked) >= self.blocked_limit:
            raise ValueError("blocked-stream limit exceeded")
        self.blocked[stream] = required
        return False

    def insertions(self, count: int) -> list[int]:
        if count < self.received:
            raise ValueError("insert count must not decrease")
        self.received = count
        ready = sorted(s for s, r in self.blocked.items() if r <= count)
        for s in ready:
            del self.blocked[s]
        return ready

    def cancel(self, stream: int) -> None:
        self.blocked.pop(stream, None)


def early_policy(early: bool, approved_replay_tolerant: bool) -> str:
    """Conservative local policy; approval is an application decision."""
    if early and not approved_replay_tolerant:
        return "425"
    return "proceed"


def retry_425(sent_early: bool, replayable_content: bool) -> str:
    """Local bounded decision; caller must also enforce retry budget."""
    if sent_early and replayable_content:
        return "retry_after_handshake"
    return "review"
