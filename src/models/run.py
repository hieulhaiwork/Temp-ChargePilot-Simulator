"""Immutable server-owned database scope, independent of client-supplied identifiers."""

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class RunScope:
    run_id: str
    owner_fence: str
    lock_pid: int
