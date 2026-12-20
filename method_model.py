"""Small deterministic method-semantics model, not an HTTP server."""
from dataclasses import dataclass, field

SAFE = frozenset({"GET", "HEAD", "OPTIONS", "TRACE"})
IDEMPOTENT = SAFE | {"PUT", "DELETE"}

@dataclass
class DraftRegistry:
    drafts: dict[str, str] = field(default_factory=dict)
    next_number: int = 1
    requests: int = 0

    def get(self, key: str):
        self.requests += 1
        return (200, self.drafts[key]) if key in self.drafts else (404, None)

    def put(self, key: str, label: str):
        self.requests += 1
        status = 204 if key in self.drafts else 201
        self.drafts[key] = label
        return status

    def delete(self, key: str):
        self.requests += 1
        if key not in self.drafts:
            return 404
        del self.drafts[key]
        return 204

    def post(self, label: str):
        self.requests += 1
        key = f"draft-{self.next_number}"
        self.next_number += 1
        self.drafts[key] = label
        return 201, key

def retry_decision(method: str, *, transient: bool, replayable: bool,
                   remaining_seconds: float, delay_seconds: float,
                   already_retried: bool = False,
                   proven_unapplied: bool = False,
                   documented_repeatable: bool = False) -> bool:
    """Conservative teaching policy; callers must supply trustworthy facts.
    Does not detect failures, calculate delays, or send a network request.
    """
    import math
    if not math.isfinite(remaining_seconds) or not math.isfinite(delay_seconds):
        return False
    if (not transient or not replayable or already_retried or
            delay_seconds < 0 or remaining_seconds <= delay_seconds):
        return False
    return (method in IDEMPOTENT or proven_unapplied or documented_repeatable)
