"""Pausable simulation clock and interaction freeze leases for Primary Runtime (Product Finalization G2).

Separates three distinct runtime states:
  1. Internal decision lock (`StationRuntime._read_clock_paused`) — short lock around replanning boundaries.
  2. Interaction freeze (`SimulationClock` holds) — user-facing freeze while interacting with Live Demo UI/AI.
  3. Pending safety hold (`StationRuntime._pending_safety`) — hard safety violation awaiting emergency handling.

Uses monotonic wall-clock elapsed time (`time.monotonic` by default, injectable for deterministic tests)
so simulation time never catches up across paused intervals and does not depend on wall-clock jumps.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from threading import RLock
from typing import Literal
from uuid import uuid4

from src.models.api import ErrorCode
from src.services.errors import DomainError

DEFAULT_HOLD_TTL_SECONDS = 120.0
DEFAULT_HEARTBEAT_SECONDS = 30.0
MIN_HOLD_TTL_SECONDS = 5.0
MAX_HOLD_TTL_SECONDS = 300.0

PublicPauseReason = Literal["interaction_freeze", "safety_hold"]


@dataclass(frozen=True)
class ClockHold:
    """Active interaction freeze lease owned by an authenticated user."""

    hold_id: str
    owner_user_id: str
    owner_role: str
    reason: str
    acquired_mono: float
    expires_mono: float
    ttl_seconds: float


@dataclass(frozen=True)
class ClockStatus:
    """Public-safe status snapshot of Primary Runtime simulation clock (no private user IDs/tokens)."""

    station_now: datetime
    time_scale: float
    state: Literal["running", "paused"]
    paused: bool
    pause_reason: PublicPauseReason | None
    active_hold_count: int
    safety_hold: bool
    hold_ttl_seconds: float
    heartbeat_interval_seconds: float


class SimulationClock:
    """Monotonic-backed simulation clock with ref-counted, TTL-bounded interaction freeze leases."""

    def __init__(
        self,
        *,
        origin_station_time: datetime,
        time_scale: float = 1.0,
        monotonic: Callable[[], float] = time.monotonic,
        hold_ttl_seconds: float = DEFAULT_HOLD_TTL_SECONDS,
        heartbeat_interval_seconds: float = DEFAULT_HEARTBEAT_SECONDS,
    ) -> None:
        if origin_station_time.tzinfo is None:
            raise ValueError("origin_station_time phải có múi giờ")
        if time_scale <= 0:
            raise ValueError("time_scale phải > 0")
        self._lock = RLock()
        self._tz = origin_station_time.tzinfo
        self._time_scale = float(time_scale)
        self._monotonic = monotonic
        self._hold_ttl_seconds = float(hold_ttl_seconds)
        self._heartbeat_interval_seconds = float(heartbeat_interval_seconds)
        self._anchor_station = origin_station_time
        self._anchor_mono = float(monotonic())
        self._holds: dict[str, ClockHold] = {}
        self._frozen_at: datetime | None = None

    @property
    def time_scale(self) -> float:
        return self._time_scale

    @property
    def hold_ttl_seconds(self) -> float:
        return self._hold_ttl_seconds

    @property
    def heartbeat_interval_seconds(self) -> float:
        return self._heartbeat_interval_seconds

    def _prune_expired_locked(self, now_mono: float) -> None:
        """Expire stale leases and rebase anchor to latest expiry without catching up paused time."""
        if not self._holds:
            return
        expired = [hid for hid, hold in self._holds.items() if hold.expires_mono <= now_mono]
        if not expired:
            return
        latest_expiry = max(self._holds[hid].expires_mono for hid in expired)
        for hid in expired:
            del self._holds[hid]
        if not self._holds and self._frozen_at is not None:
            # Rebase to the exact moment the last lease expired so paused wall time is never caught up.
            self._anchor_station = self._frozen_at
            self._anchor_mono = min(now_mono, latest_expiry)
            self._frozen_at = None

    def _now_locked(self, now_mono: float) -> datetime:
        self._prune_expired_locked(now_mono)
        if self._frozen_at is not None:
            return self._frozen_at
        elapsed_real = max(0.0, now_mono - self._anchor_mono)
        return (self._anchor_station + timedelta(seconds=elapsed_real * self._time_scale)).astimezone(self._tz)

    def now(self) -> datetime:
        """Return current timezone-aware station time."""
        with self._lock:
            return self._now_locked(float(self._monotonic()))

    def __call__(self) -> datetime:
        return self.now()

    def is_paused(self) -> bool:
        """True iff at least one non-expired interaction freeze lease is active."""
        with self._lock:
            self._prune_expired_locked(float(self._monotonic()))
            return self._frozen_at is not None

    def active_hold_count(self) -> int:
        with self._lock:
            self._prune_expired_locked(float(self._monotonic()))
            return len(self._holds)

    def _resolve_ttl(self, ttl_seconds: float | None) -> float:
        ttl = self._hold_ttl_seconds if ttl_seconds is None else float(ttl_seconds)
        if not (MIN_HOLD_TTL_SECONDS <= ttl <= MAX_HOLD_TTL_SECONDS):
            raise ValueError(f"ttl_seconds phải trong [{MIN_HOLD_TTL_SECONDS}, {MAX_HOLD_TTL_SECONDS}]")
        return ttl

    def acquire_hold(
        self,
        *,
        owner_user_id: str,
        owner_role: str,
        reason: str = "interaction",
        hold_id: str | None = None,
        ttl_seconds: float | None = None,
    ) -> ClockHold:
        """Acquire or idempotently renew an interaction freeze lease."""
        ttl = self._resolve_ttl(ttl_seconds)
        with self._lock:
            now_mono = float(self._monotonic())
            current_station = self._now_locked(now_mono)
            resolved_id = (hold_id or "").strip() or uuid4().hex
            existing = self._holds.get(resolved_id)
            if existing is not None:
                if existing.owner_user_id != owner_user_id or existing.owner_role != owner_role:
                    raise DomainError(ErrorCode.FORBIDDEN, "Không thể gia hạn phiên tạm dừng của người dùng khác")
                updated = ClockHold(
                    hold_id=existing.hold_id,
                    owner_user_id=existing.owner_user_id,
                    owner_role=existing.owner_role,
                    reason=existing.reason,
                    acquired_mono=existing.acquired_mono,
                    expires_mono=now_mono + ttl,
                    ttl_seconds=ttl,
                )
                self._holds[resolved_id] = updated
                return updated

            if self._frozen_at is None:
                self._frozen_at = current_station
            hold = ClockHold(
                hold_id=resolved_id,
                owner_user_id=owner_user_id,
                owner_role=owner_role,
                reason=reason or "interaction",
                acquired_mono=now_mono,
                expires_mono=now_mono + ttl,
                ttl_seconds=ttl,
            )
            self._holds[resolved_id] = hold
            return hold

    def renew_hold(
        self,
        hold_id: str,
        *,
        owner_user_id: str,
        owner_role: str,
        ttl_seconds: float | None = None,
    ) -> ClockHold:
        """Renew an existing lease owned by the same user and role."""
        ttl = self._resolve_ttl(ttl_seconds)
        with self._lock:
            now_mono = float(self._monotonic())
            self._prune_expired_locked(now_mono)
            existing = self._holds.get(hold_id)
            if existing is None:
                raise DomainError(ErrorCode.NOT_FOUND, "Phiên tạm dừng đồng hồ không tồn tại hoặc đã hết hạn")
            if existing.owner_user_id != owner_user_id or existing.owner_role != owner_role:
                raise DomainError(ErrorCode.FORBIDDEN, "Không thể gia hạn phiên tạm dừng của người dùng khác")
            updated = ClockHold(
                hold_id=existing.hold_id,
                owner_user_id=existing.owner_user_id,
                owner_role=existing.owner_role,
                reason=existing.reason,
                acquired_mono=existing.acquired_mono,
                expires_mono=now_mono + ttl,
                ttl_seconds=ttl,
            )
            self._holds[hold_id] = updated
            return updated

    def release_hold(
        self,
        hold_id: str,
        *,
        owner_user_id: str,
        owner_role: str,
    ) -> bool:
        """Idempotently release an interaction freeze lease; resumes clock if it was the last hold."""
        with self._lock:
            now_mono = float(self._monotonic())
            self._prune_expired_locked(now_mono)
            existing = self._holds.get(hold_id)
            if existing is None:
                return False
            if existing.owner_user_id != owner_user_id or existing.owner_role != owner_role:
                raise DomainError(ErrorCode.FORBIDDEN, "Không thể giải phóng phiên tạm dừng của người dùng khác")
            del self._holds[hold_id]
            if not self._holds and self._frozen_at is not None:
                self._anchor_station = self._frozen_at
                self._anchor_mono = now_mono
                self._frozen_at = None
            return True

    def status(self, *, safety_hold: bool = False) -> ClockStatus:
        """Return public-safe clock status snapshot."""
        with self._lock:
            now_mono = float(self._monotonic())
            station_now = self._now_locked(now_mono)
            frozen = self._frozen_at is not None
            hold_count = len(self._holds)
        pause_reason: PublicPauseReason | None = None
        if frozen:
            pause_reason = "interaction_freeze"
        elif safety_hold:
            pause_reason = "safety_hold"
        paused = frozen or safety_hold
        return ClockStatus(
            station_now=station_now,
            time_scale=self._time_scale,
            state="paused" if paused else "running",
            paused=paused,
            pause_reason=pause_reason,
            active_hold_count=hold_count,
            safety_hold=safety_hold,
            hold_ttl_seconds=self._hold_ttl_seconds,
            heartbeat_interval_seconds=self._heartbeat_interval_seconds,
        )
