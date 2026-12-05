"""Xác thực 2 vai trò resident / operator (FR1, AC8) + hồ sơ cư dân (F8) — ADR-006.

Thiết kế (docs/plan/10-backend.md §4.3):
- Tài khoản ở bảng `users`, đọc/ghi qua services.repository. KHÔNG có mật khẩu nào trong repo:
  tài khoản được provision tường minh từ SEED_USERS_JSON trước khi chạy sản phẩm.
- Mật khẩu: hashlib.scrypt của stdlib, so sánh bằng hmac.compare_digest.
- Token: JWT HS256 ký bằng settings.jwt_secret (PyJWT). Claim: sub = user_id GIẢ DANH, role,
  name, iat, exp (settings.jwt_ttl_minutes). Không có refresh token.
- Lỗi xác thực ném DomainError(UNAUTHENTICATED) — không trả user rỗng.
- JWT_SECRET bắt buộc ở production (validator trong src/config.py). Ngoài production, thiếu secret thì
  dùng một secret ngẫu nhiên theo process (token mất hiệu lực khi restart) và ghi cảnh báo.

Owner: TV3. Task: T1.7 (xác thực), T2.8 (hồ sơ).
"""

import base64
import hashlib
import hmac
import json
import logging
import secrets
import threading
from datetime import UTC, datetime, timedelta
from functools import lru_cache
from uuid import NAMESPACE_URL, uuid4, uuid5

import jwt

from src.config import get_settings
from src.models.api import (
    ErrorCode,
    ProfileUpdateRequest,
    ResidentProfile,
    ResidentRegistrationRequest,
    TokenResponse,
    UserProfile,
)
from src.models.control import Role
from src.models.identity import MAX_ACCOUNT_PASSWORD_LENGTH, MIN_ACCOUNT_PASSWORD_LENGTH, UserRecord, demo_account_kind
from src.services import catalog, repository
from src.services.errors import DomainError

logger = logging.getLogger(__name__)

_ALGORITHM = "HS256"
# scrypt: N=2^14, r=8, p=1 (~16 MB RAM) — bound concurrent scrypt calls to protect single-worker RAM.
_SCRYPT_N, _SCRYPT_R, _SCRYPT_P = 2**14, 8, 1
_SCRYPT_SEMAPHORE = threading.Semaphore(4)
_BAD_CREDENTIALS = "Email hoặc mật khẩu không đúng"
# Hash giả để email không tồn tại vẫn tốn đúng một lần scrypt (không lộ email nào có thật qua thời gian phản hồi).
_DUMMY_HASH: str | None = None


def _b64(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def _unb64(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def hash_password(password: str) -> str:
    """Băm scrypt, trả chuỗi tự mô tả dạng `scrypt$n$r$p$salt_b64$hash_b64`."""
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(password.encode("utf-8"), salt=salt, n=_SCRYPT_N, r=_SCRYPT_R, p=_SCRYPT_P, dklen=32)
    return f"scrypt${_SCRYPT_N}${_SCRYPT_R}${_SCRYPT_P}${_b64(salt)}${_b64(digest)}"


def verify_password(password: str, password_hash: str) -> bool:
    try:
        scheme, n, r, p, salt, expected = password_hash.split("$")
        if scheme != "scrypt":
            return False
        expected_raw = _unb64(expected)
        with _SCRYPT_SEMAPHORE:
            digest = hashlib.scrypt(
                password.encode("utf-8"), salt=_unb64(salt), n=int(n), r=int(r), p=int(p), dklen=len(expected_raw)
            )
    except (ValueError, TypeError):
        return False
    return hmac.compare_digest(digest, expected_raw)


@lru_cache(maxsize=1)
def _ephemeral_secret() -> str:
    logger.warning("JWT_SECRET trống — dùng secret ngẫu nhiên của process (chỉ dev/test; token mất khi restart)")
    return secrets.token_urlsafe(48)


def _secret() -> str:
    return get_settings().jwt_secret or _ephemeral_secret()


def _credential_stamp(user: UserRecord) -> str:
    # Bind demo JWTs to their current credential without disclosing the password hash.
    return hmac.new(
        _secret().encode(), f"demo-credential:{user.user_id}:{user.password_hash}".encode(), hashlib.sha256
    ).hexdigest()


def _issue_token(user: UserRecord, *, local_operator: bool = False) -> str:
    now = datetime.now(UTC)
    claims = {
        "sub": user.user_id,
        "role": user.role.value,
        "name": user.display_name,
        "iat": now,
        "jti": uuid4().hex,
        "exp": now
        + timedelta(
            minutes=min(60, get_settings().jwt_ttl_minutes) if local_operator else get_settings().jwt_ttl_minutes
        ),
        "local_operator": local_operator,
    }
    if user.account_kind == "account" and demo_account_kind(user.email, user.role.value):
        claims["credential_stamp"] = _credential_stamp(user)
    return jwt.encode(claims, _secret(), algorithm=_ALGORITHM)


LOCAL_OPERATOR_ID = "demo-operator-an"


def ensure_local_operator() -> None:
    repository.create_seed_account(
        UserRecord(
            user_id=LOCAL_OPERATOR_ID,
            email="local-operator@persona.invalid",
            role=Role.OPERATOR,
            display_name="Vận hành",
            account_kind="local_operator",
            created_at=datetime.now(UTC),
        )
    )


def start_local_operator_session() -> TokenResponse:
    user = repository.get_user(LOCAL_OPERATOR_ID)
    if (
        user is None
        or user.deleted_at is not None
        or user.account_kind != "local_operator"
        or user.role != Role.OPERATOR
    ):
        raise DomainError(ErrorCode.NOT_FOUND, "Operator cục bộ không khả dụng")
    return TokenResponse(
        access_token=_issue_token(user, local_operator=True),
        role=user.role,
        user_id=user.user_id,
        display_name=user.display_name,
    )


def authenticate(email: str, password: str) -> TokenResponse:
    global _DUMMY_HASH
    user = repository.get_user_by_email(email)
    if user is None or user.deleted_at is not None or user.account_kind != "account" or not user.password_hash:
        _DUMMY_HASH = _DUMMY_HASH or hash_password(secrets.token_urlsafe(8))
        verify_password(password, _DUMMY_HASH)
        raise DomainError(ErrorCode.UNAUTHENTICATED, _BAD_CREDENTIALS)
    if not verify_password(password, user.password_hash):
        raise DomainError(ErrorCode.UNAUTHENTICATED, _BAD_CREDENTIALS)
    return TokenResponse(
        access_token=_issue_token(user), role=user.role, user_id=user.user_id, display_name=user.display_name
    )


def register_resident(body: ResidentRegistrationRequest) -> TokenResponse:
    """Create-only; no role escalation, no demo identity takeover, no live booking mutation."""
    user = UserRecord(
        user_id=uuid4().hex,
        email=body.email,
        display_name=body.display_name,
        role=Role.RESIDENT,
        password_hash=hash_password(body.password),
        created_at=datetime.now(UTC),
    )
    try:
        if not repository.create_seed_account(user):
            raise ValueError("Account already exists")
    except ValueError:
        raise DomainError(ErrorCode.BOOKING_CONFLICT, "Không thể tạo tài khoản với email này.") from None
    return TokenResponse(
        access_token=_issue_token(user), role=user.role, user_id=user.user_id, display_name=user.display_name
    )


def decode_token(token: str, *, local_operator_allowed: bool = False) -> UserProfile:
    """Giải mã + kiểm chữ ký/hạn token. Token sai phải raise lỗi 401, không trả user rỗng.

    Đọc lại user từ DB: tài khoản đã xoá thì token cũ hết hiệu lực ngay; vehicle_model luôn mới nhất.
    """
    try:
        claims = jwt.decode(token, _secret(), algorithms=[_ALGORITHM], options={"require": ["sub", "exp", "role"]})
    except jwt.PyJWTError as exc:
        raise DomainError(ErrorCode.UNAUTHENTICATED, "Phiên đăng nhập không hợp lệ hoặc đã hết hạn") from exc
    user = repository.get_user(str(claims["sub"]))
    if user is None or user.deleted_at is not None or user.role.value != claims["role"]:
        raise DomainError(ErrorCode.UNAUTHENTICATED, "Phiên đăng nhập không hợp lệ hoặc đã hết hạn")
    local_token = claims.get("local_operator") is True
    if local_token:
        if not local_operator_allowed or user.account_kind != "local_operator" or user.user_id != LOCAL_OPERATOR_ID:
            raise DomainError(ErrorCode.UNAUTHENTICATED, "Phiên đăng nhập cục bộ không hợp lệ")
    elif user.account_kind != "account":
        raise DomainError(ErrorCode.UNAUTHENTICATED, "Phiên đăng nhập không hợp lệ")
    elif demo_account_kind(user.email, user.role.value):
        stamp = claims.get("credential_stamp")
        if not isinstance(stamp, str) or not stamp.isascii() or not hmac.compare_digest(stamp, _credential_stamp(user)):
            raise DomainError(ErrorCode.UNAUTHENTICATED, "Phiên demo đã hết hiệu lực; vui lòng đăng nhập lại")
    model, default_vehicle_id = _default_vehicle(user)
    return UserProfile(
        user_id=user.user_id,
        role=user.role,
        display_name=user.display_name,
        vehicle_model=model,
        default_vehicle_id=default_vehicle_id,
    )


def ensure_seed_users(*, strict: bool = False, require_catalog: bool = False) -> int:
    """Explicit create-only provisioning; existing credentials/preferences are never overwritten."""
    raw = get_settings().seed_users_json.strip()
    if not raw:
        if strict:
            raise ValueError("SEED_USERS_JSON is empty")
        return 0
    try:
        items = json.loads(raw)
        if not isinstance(items, list):
            raise ValueError("SEED_USERS_JSON requires an array")
        records = []
        for item in items:
            email = str(item["email"]).strip().lower()
            password = item["password"]
            if (
                "@" not in email
                or not isinstance(password, str)
                or not MIN_ACCOUNT_PASSWORD_LENGTH <= len(password) <= MAX_ACCOUNT_PASSWORD_LENGTH
                or "\x00" in password
            ):
                raise ValueError("Invalid seed account")
            role = Role(item.get("role", "resident"))
            # Stable seed identity survives account anonymization; rerunning seed cannot resurrect it.
            seed_id = item.get("seed_id", email)
            user_id = f"acct-{uuid5(NAMESPACE_URL, f'chargepilot-seed:{seed_id}').hex[:24]}"
            model = item.get("vehicle_model")
            if role != Role.RESIDENT and model is not None:
                raise ValueError("Only resident accounts own cars")
            records.append(
                UserRecord(
                    user_id=user_id,
                    email=email,
                    password_hash=hash_password(password),
                    role=role,
                    display_name=item.get("display_name") or email.split("@")[0],
                    vehicle_model=model,
                    default_soc_target=item.get("default_soc_target"),
                    created_at=datetime.now(UTC),
                )
            )
        if len({r.email for r in records}) != len(records) or len({r.user_id for r in records}) != len(records):
            raise ValueError("Duplicate seed identity")
        repository.create_seed_accounts(records, require_catalog=require_catalog)
        return len(records)
    except (KeyError, ValueError, TypeError):
        if strict:
            raise ValueError("Seed account provisioning refused; check identities and catalog") from None
        logger.warning("Invalid seed account configuration; no credentials logged")
        return 0


def _default_vehicle(user: UserRecord) -> tuple[str | None, str | None]:
    if user.role == Role.RESIDENT and user.account_kind == "account":
        car = next((car for car in repository.list_owned_vehicles(user.user_id) if car.is_default), None)
        if car:
            return car.vehicle_model, car.vehicle_id
    return user.vehicle_model, None


def _resident(user_id: str) -> UserRecord:
    user = repository.get_user(user_id)
    if user is None or user.deleted_at is not None:
        raise DomainError(ErrorCode.NOT_FOUND, "Không tìm thấy tài khoản")
    return user


def _to_profile(user: UserRecord) -> ResidentProfile:
    model, default_vehicle_id = _default_vehicle(user)
    return ResidentProfile(
        user_id=user.user_id,
        display_name=user.display_name,
        vehicle_model=model,
        default_vehicle_id=default_vehicle_id,
        default_soc_target=user.default_soc_target,
        consent=user.consent,
    )


def get_profile(user_id: str) -> ResidentProfile:
    return _to_profile(_resident(user_id))


def update_profile(user_id: str, patch: ProfileUpdateRequest) -> ResidentProfile:
    """NFR riêng tư: cho phép sửa thông tin. vehicle_model phải có trong danh mục."""
    _resident(user_id)
    changes = patch.model_dump(exclude_none=True)
    if "vehicle_model" in changes:
        if catalog.current_vehicle_catalog().versioned:
            raise DomainError(ErrorCode.BOOKING_CONFLICT, "Chọn xe mặc định trong danh sách xe thuộc sở hữu")
        try:
            changes["vehicle_model"] = catalog.get_vehicle(changes["vehicle_model"]).vehicle_model
        except catalog.UnknownVehicleError:
            raise DomainError(
                ErrorCode.NOT_FOUND, f"Không có mẫu xe {changes['vehicle_model']!r} trong danh mục"
            ) from None
    return _to_profile(repository.update_profile_fields(user_id, changes))


async def delete_account(user_id: str) -> None:
    """NFR riêng tư: cho phép xoá. Ẩn danh hoá (repository.anonymize_user) + huỷ booking đang hiệu lực.

    Booking cũ và nhật ký quyết định giữ lại dưới user_id giả danh để FR14 còn nguyên vẹn. Lịch được
    tính lại ở lần sự kiện / TICK kế tiếp của control loop.
    """
    _resident(user_id)
    active = repository.active_booking(user_id)
    if active is not None:
        from src.services import charging_service

        await charging_service.cancel(active.booking_id, user_id)
    repository.anonymize_user(user_id, datetime.now(UTC))
