import json
from hashlib import sha256

TRANSITIONS = {
    "Created": {"Queued"},
    "Queued": {"Submitted", "Expired", "Failed", "Review"},
    "Submitted": {"Queued", "Pending", "Cancelled", "Failed", "Review"},
    "Pending": {"Queued", "Succeeded", "Expired", "Review"},
    "Review": {"Queued", "Pending", "Succeeded", "Expired", "Failed", "Cancelled"},
    "Expired": {"Succeeded"},
    "Succeeded": set(),
    "Cancelled": set(),
    "Failed": set(),
}


def transition(doc, state):
    if doc.status == state:
        return
    if state not in TRANSITIONS.get(doc.status, set()):
        raise ValueError(f"Invalid payment transition from {doc.status} to {state}")
    doc.status = state


def key(*parts):
    data = json.dumps(parts, default=str, separators=(",", ":"), ensure_ascii=False)
    return sha256(data.encode()).hexdigest()


def retry_delay(attempt, base, ceiling=3600):
    return min(ceiling, base * 2 ** min(max(attempt - 1, 0), 12))
