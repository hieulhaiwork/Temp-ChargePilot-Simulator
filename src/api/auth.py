"""S1 — đăng nhập 2 vai trò (FR1, AC8). Owner: TV3. Task: T1.7."""

import threading
import time
from collections import defaultdict, deque

from fastapi import APIRouter, HTTPException, Request, Response, status

from src.api.deps import CurrentUser
from src.models.api import LoginRequest, TokenResponse, UserProfile
from src.services import auth as auth_service

router = APIRouter(prefix="/auth", tags=["auth"])

_LOGIN_WINDOW_S = 60.0
_MAX_LOGIN_ATTEMPTS_PER_IP = 20
_MAX_LOGIN_ATTEMPTS_PER_EMAIL = 10
_login_lock = threading.Lock()
_ip_attempts: dict[str, deque[float]] = defaultdict(deque)
_email_attempts: dict[str, deque[float]] = defaultdict(deque)


def reset_login_rate_limits() -> None:
    """Clear in-memory login rate-limit buckets (for tests)."""
    with _login_lock:
        _ip_attempts.clear()
        _email_attempts.clear()


def _check_rate_limit(bucket: dict[str, deque[float]], key: str, limit: int, now: float) -> None:
    q = bucket[key]
    cutoff = now - _LOGIN_WINDOW_S
    while q and q[0] <= cutoff:
        q.popleft()
    if len(q) >= limit:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many login attempts. Please try again later.",
        )
    q.append(now)


@router.post("/login", response_model=TokenResponse)
def login(body: LoginRequest, request: Request, response: Response) -> TokenResponse:
    """Đăng nhập → JWT + vai trò (frontend điều hướng resident → S2, operator → S5)."""
    now = time.monotonic()
    client_ip = request.client.host if request.client else "unknown"
    email_key = body.email.strip().lower()
    with _login_lock:
        _check_rate_limit(_ip_attempts, client_ip, _MAX_LOGIN_ATTEMPTS_PER_IP, now)
        _check_rate_limit(_email_attempts, email_key, _MAX_LOGIN_ATTEMPTS_PER_EMAIL, now)
    response.headers["Cache-Control"] = "no-store"
    return auth_service.authenticate(body.email, body.password)


@router.get("/me", response_model=UserProfile)
async def me(user: CurrentUser) -> UserProfile:
    return user
