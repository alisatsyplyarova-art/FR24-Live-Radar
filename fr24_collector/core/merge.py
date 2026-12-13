"""Deterministic field merge with provenance and conflict retention."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Generic, TypeVar

from .models import FieldValue


T = TypeVar("T")


@dataclass(frozen=True)
class MergeDecision(Generic[T]):
    value: FieldValue[T] | None
    changed: bool
    conflict: dict | None = None
    reason: str = ""


def merge_field(
    current: FieldValue[T] | None,
    incoming: FieldValue[T] | None,
    *,
    source_priority: dict[str, int] | None = None,
) -> MergeDecision[T]:
    """Merge two observations without allowing missing data to erase good data.

    Source priority is deliberately supplied per field by the caller. There is
    no universal FR24 source ranking: authority depends on the field semantics.
    """
    if incoming is None:
        return MergeDecision(current, False, reason="incoming value is missing")
    if current is None:
        return MergeDecision(incoming, True, reason="initial value")
    if incoming.value == current.value:
        winner = incoming if incoming.observed_at >= current.observed_at else current
        return MergeDecision(winner, winner is not current, reason="same value; newest provenance retained")

    priorities = source_priority or {}
    current_priority = priorities.get(current.source.value, 0)
    incoming_priority = priorities.get(incoming.source.value, 0)
    if incoming_priority != current_priority:
        winner = incoming if incoming_priority > current_priority else current
        reason = "source priority"
    else:
        winner = incoming if incoming.observed_at > current.observed_at else current
        reason = "observation time"

    conflict = {
        "current_value": current.value,
        "incoming_value": incoming.value,
        "selected_value": winner.value,
        "current_source": current.source.value,
        "incoming_source": incoming.source.value,
        "current_observed_at": current.observed_at.isoformat(),
        "incoming_observed_at": incoming.observed_at.isoformat(),
        "resolution": reason,
    }
    return MergeDecision(winner, winner is not current, conflict, reason)
