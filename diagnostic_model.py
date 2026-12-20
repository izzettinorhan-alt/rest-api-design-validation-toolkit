"""Small evidence classifier. Does not infer operation execution or root cause."""
from dataclasses import dataclass
import math


@dataclass(frozen=True)
class Observation:
    version: str | None
    status: int | None
    exit_code: int
    complete: bool | None
    contract_valid: bool | None = None


def assess(o: Observation, expected_version: str | None = None) -> tuple[str, str]:
    if o.status is not None and not 100 <= o.status <= 599:
        raise ValueError("invalid observed HTTP status")
    if o.exit_code < 0:
        raise ValueError("invalid tool exit code")
    version = ("unknown" if o.version is None else
               "not_required" if expected_version is None else
               "match" if o.version == expected_version else "mismatch")
    if o.status is None:
        return "no_http_status", version
    if o.complete is False:
        return "incomplete_message", version
    if o.complete is None:
        return "completion_unknown", version
    if o.exit_code != 0:
        return "tool_reported_failure", version
    if o.status < 200:
        return "no_final_status", version
    if o.status >= 400:
        return "http_error_response", version
    if o.status >= 300:
        return "redirection_or_revalidation", version
    if o.contract_valid is False:
        return "contract_failed", version
    if o.contract_valid is None:
        return "contract_unverified", version
    return "observed_contract_pass", version


def durations(connect: float, first: float, total: float) -> tuple[float,float]:
    """One completed, new direct exchange; not valid for arbitrary reuse/redirect."""
    if not all(math.isfinite(v) for v in (connect,first,total)):
        raise ValueError("non-finite timestamp")
    if not 0 <= connect <= first <= total:
        raise ValueError("inconsistent timestamps")
    return first-connect, total-first
