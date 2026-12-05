"""Typed launcher input and explicit environment for the separately owned children."""

import json
import os
import re
import secrets
from pathlib import Path
from typing import Annotated, Literal
from urllib.parse import urlsplit

from dotenv import dotenv_values
from pydantic import BaseModel, ConfigDict, Field, SecretStr, field_validator, model_validator
from sqlalchemy.engine import URL

from scripts.seed_catalog import load_manifest
from src.config import FROZEN_LIVE_STRATEGIES, RND_LIVE_POLICY_IDS, Settings
from src.db.session import SAFE_CONNECTION_OPTIONS, postgresql_url
from src.models.identity import MAX_ACCOUNT_PASSWORD_LENGTH, MIN_ACCOUNT_PASSWORD_LENGTH
from src.models.simulation import ScenarioPurpose
from src.optimizer.registry import policy_specs
from src.services import catalog, runtime
from src.services.policy_display import display_name

ROOT = Path(__file__).resolve().parents[2]
BACKEND = "http://127.0.0.1:8000"
WEBSITE = "http://localhost:3000"
GEMINI_HOST = "generativelanguage.googleapis.com"
PROJECT = re.compile(r"[a-z0-9][a-z0-9_-]{0,62}\Z")
FORCED = {
    "app_env": "development",
    "app_host": "127.0.0.1",
    "app_port": 8000,
    "cors_origins": WEBSITE,
    "cors_origin_regex": "",
    "control_loop_enabled": True,
    "g7_isolated_checkpoint": True,
    "agent_demo_services": False,
    "local_operator_bootstrap": False,
    "interactive_run_id": "",
    "seed_users_json": "",
    "decision_trace_dir": "",
    "log_level": "INFO",
    "station_engine": "hybrid",
    # Showcase product ships the merged optimizer packs; direct benchmark startup keeps its opt-in contract.
    "policy_packs": "bbf",
    "simulation_reset_enabled": True,
    "battle_policy_ids": "B0,M2b,M3a,M3b,M3a-RCL,RT3-C2,LAB2-BBF",
}
HOST_ENV = {
    "PATH",
    "HOME",
    "USER",
    "LOGNAME",
    "LANG",
    "LC_ALL",
    "TZ",
    "TMPDIR",
    "XDG_RUNTIME_DIR",
    "XDG_CONFIG_HOME",
    "WSL_DISTRO_NAME",
    "WSL_INTEROP",
    "WSLENV",
    "DISPLAY",
    "WAYLAND_DISPLAY",
    "DBUS_SESSION_BUS_ADDRESS",
    "SYSTEMROOT",
    "WINDIR",
    "USERPROFILE",
    "LOCALAPPDATA",
    "APPDATA",
}


class LauncherError(RuntimeError):
    """An error with a fixed, user-safe message."""


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, hide_input_in_errors=True)


class Choices(StrictModel):
    mode: Literal["presentation"] = "presentation"
    profile: str = Field(min_length=1, max_length=64)
    scenario: str = Field(min_length=1, max_length=64)
    policy: str = Field(min_length=1, max_length=32)
    scale: float = Field(gt=0, le=3600)
    interaction_mode: Literal["freeze", "continuous"] = "freeze"
    provider: Literal["gemini", "openai", "local", "mock"]
    negotiation: Literal["demo", "default"]
    database: Literal["existing", "dedicated"] = "existing"
    compose_project: str = ""
    start_compose: bool = False

    @field_validator("compose_project")
    @classmethod
    def valid_project(cls, value):
        if value and not PROJECT.fullmatch(value):
            raise ValueError("Invalid Compose project")
        return value

    @model_validator(mode="after")
    def verify_compose(self):
        if self.start_compose and (not self.compose_project or self.database != "existing"):
            raise ValueError("Select the existing Compose project explicitly")
        return self


class Account(StrictModel):
    role: Literal["resident", "operator"]
    email: str = Field(max_length=254, pattern=r"^[^\s@]+@[^\s@]+\.[^\s@]+$")
    name: str = Field(min_length=1, max_length=80)
    model: str | None = Field(default=None, max_length=64)
    password: SecretStr
    confirm: SecretStr
    remember: bool = False

    @model_validator(mode="after")
    def check_password(self):
        password = self.password.get_secret_value()
        if (
            not MIN_ACCOUNT_PASSWORD_LENGTH <= len(password) <= MAX_ACCOUNT_PASSWORD_LENGTH
            or password != self.confirm.get_secret_value()
        ):
            raise ValueError(
                f"Password must match and contain {MIN_ACCOUNT_PASSWORD_LENGTH}–{MAX_ACCOUNT_PASSWORD_LENGTH} characters"
            )
        if any("\x00" in value for value in (self.email, self.name, password)):
            raise ValueError("Invalid account text")
        if self.role == "operator" and self.model is not None:
            raise ValueError("Only a Resident can select a model")
        return self


class DemoCredentialRequest(StrictModel):
    choices: Choices
    operation: Literal["store", "reveal", "remove", "reset"]
    role: Literal["resident", "operator"]
    email: str = Field(max_length=254, pattern=r"^[^\s@]+@[^\s@]+\.[^\s@]+$")
    password: SecretStr | None = None
    confirm_reset: bool = False

    @model_validator(mode="after")
    def check_secret(self):
        if (self.operation == "reset") != self.confirm_reset:
            raise ValueError("Explicit reset confirmation required")
        if self.operation == "store":
            # Verifying an existing password is not account creation (legacy passwords still work).
            if self.password is None or not 1 <= len(self.password.get_secret_value()) <= MAX_ACCOUNT_PASSWORD_LENGTH:
                raise ValueError("Invalid demo password")
        elif self.password is not None:
            raise ValueError("Unexpected password")
        return self


class CreateOperator(StrictModel):
    choices: Choices
    email: str = Field(max_length=254, pattern=r"^[^\s@]+@[^\s@]+\.[^\s@]+$")
    name: str = Field(min_length=1, max_length=80)
    confirm: bool

    @model_validator(mode="after")
    def validate_operator(self):
        if not self.confirm or self.email.lower().rsplit("@", 1)[1] != "example.demo.invalid" or not self.name.strip():
            raise ValueError("Chỉ tạo Operator demo và cần xác nhận")
        if "\x00" in self.name or "\x00" in self.email:
            raise ValueError("Invalid account")
        return self


class ASRProbe(StrictModel):
    choices: Choices
    audio_base64: str = Field(min_length=4, max_length=350000)
    mime_type: str = Field(min_length=1, max_length=80)


class AccountSelection(StrictModel):
    choices: Choices
    accounts: Annotated[list[Account], Field(max_length=2)] = Field(default_factory=list)

    @model_validator(mode="after")
    def unique_accounts(self):
        if len({a.role for a in self.accounts}) != len(self.accounts) or len(
            {a.email.lower() for a in self.accounts}
        ) != len(self.accounts):
            raise ValueError("Use separate email addresses for Resident and Operator")
        return self


class Provision(AccountSelection):
    accounts: Annotated[list[Account], Field(min_length=1, max_length=2)]


class Start(AccountSelection):
    # Legacy non-empty accounts are refused by the controller, not silently seeded.
    confirm_new_run: bool = False


class FileSettings(Settings):
    @classmethod
    def settings_customise_sources(
        cls, settings_cls, init_settings, env_settings, dotenv_settings, file_secret_settings
    ):
        return (init_settings,)


def host_env():
    return {name: value for name, value in os.environ.items() if name in HOST_ENV}


def backend_env(settings: Settings):
    values = settings.model_dump()
    values.pop("interactive_run_id")  # Runtime creates its own UUID in development.
    return (
        host_env()
        | {key.upper(): str(value) for key, value in values.items()}
        | {
            "CHARGEPILOT_DEMO_ENABLED": "1",
            "LANGCHAIN_TRACING": "false",
            "LANGCHAIN_TRACING_V2": "false",
            "LANGSMITH_TRACING": "false",
            "PIP_NO_CACHE_DIR": "1",
            "PYTHONUNBUFFERED": "1",
        }
    )


def atomic_json(path: Path, data: dict):
    temporary = path.with_name(f".{path.name}-{secrets.token_hex(8)}")
    with os.fdopen(os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as stream:
        json.dump(data, stream, ensure_ascii=False)
        stream.write("\n")
    temporary.replace(path)


def local_url(value: str) -> URL:
    parsed = postgresql_url(value)
    if (
        parsed.host not in {"127.0.0.1", "localhost", "::1"}
        or parsed.database in {"postgres", "template0", "template1", "chargepilot_test"}
        or parsed.username == "chargepilot_test"
        or set(parsed.query) - SAFE_CONNECTION_OPTIONS
        or not re.fullmatch(r"[A-Za-z0-9_-]{1,63}", parsed.database)
        or not 1 <= (parsed.port if parsed.port is not None else 5432) <= 65535
    ):
        raise LauncherError(
            "Chọn DATABASE_URL PostgreSQL loopback của checkpoint riêng với role ứng dụng và cổng hợp lệ."
        )
    return parsed


def target_summary(value):
    if not value:
        return {"configured": False}
    try:
        url = local_url(value)
    except (ValueError, LauncherError):
        return {"configured": False, "invalid": True}
    return {"configured": True, "host": url.host, "port": url.port or 5432, "name": url.database}


def endpoint(value: str):
    parts = urlsplit(value)
    if (
        parts.scheme not in {"https", "http"}
        or not parts.hostname
        or parts.username
        or parts.password
        or parts.query
        or parts.fragment
    ):
        raise ValueError("Invalid provider URL")
    return parts


def configured_text(value: str):
    value = value.strip()
    return bool(
        value and value.lower() not in {"your-key", "your_api_key", "changeme", "replace-me"} and "<" not in value
    )


class Configuration:
    def __init__(self):
        # Source values stay in this process and are never serialized to the UI.
        self.dotenv = {key.lower(): value for key, value in dotenv_values(ROOT / ".env").items() if value is not None}
        self.base = FileSettings(**(self.dotenv | FORCED))
        self.compose_project = self.dotenv.get("compose_project_name", "")
        if not PROJECT.fullmatch(self.compose_project):
            self.compose_project = ""
        self.models = [{"id": entry.vehicle_model, "name": entry.display_name} for entry in load_manifest()]
        runtime.enable_policy_packs(self.base.policy_packs)
        eligible = set(FROZEN_LIVE_STRATEGIES) | set(RND_LIVE_POLICY_IDS)
        registry = {spec.id: spec for spec in policy_specs()}
        self.policies = {key: spec.version for key, spec in registry.items() if key in eligible}
        if set(self.policies) != eligible:
            raise LauncherError("Registry thiếu policy Live của Showcase.")
        self.policy_labels = {key: display_name(key) for key in self.policies}
        self.battle_policies = {
            key: display_name(key) for key in self.base.battle_policy_ids.split(",") if key in registry
        }
        self.profiles = {}
        for profile in catalog.list_station_profiles():
            station = catalog.load_station_config(profile)
            scenarios = catalog.list_scenarios(profile, purpose=ScenarioPurpose.INTERACTIVE)
            self.profiles[profile] = {
                "name": station.name,
                "station_id": station.station_id,
                "ac_ports": sum(c.zone == "AC" for c in station.connectors),
                "dc_ports": sum(c.zone == "DC" for c in station.connectors),
                "ports": len(station.connectors),
                "timezone": station.timezone,
                "policy": station.planning.policy_id if station.planning else None,
                "scenarios": {
                    scenario.scenario_id: {
                        "name": scenario.name,
                        "time": scenario.start_time.strftime("%H:%M"),
                        "hours": scenario.duration_hours,
                        "description": scenario.description,
                        "vehicles": scenario.n_vehicles,
                        "incidents": len(scenario.incidents),
                    }
                    for scenario in scenarios
                },
            }

    def defaults(self):
        profiles = [key for key, value in self.profiles.items() if value["scenarios"]]
        if not profiles:
            raise LauncherError("Repository chưa có profile với kịch bản Interactive hợp lệ.")
        profile = self.base.station_profile if self.base.station_profile in profiles else profiles[0]
        scenarios = self.profiles[profile]["scenarios"]
        scenario = (
            self.base.interactive_scenario if self.base.interactive_scenario in scenarios else next(iter(scenarios))
        )
        policy = self.profiles[profile]["policy"] or self.base.live_policy_id or self.base.live_strategy
        provider = self.base.llm_provider
        if provider == "openai" and self.is_gemini():
            provider = "gemini"
        return Choices(
            profile=profile,
            scenario=scenario,
            policy=policy if policy in self.policies else next(iter(self.policies)),
            interaction_mode=self.base.interaction_mode,
            scale=self.base.sim_time_scale if "sim_time_scale" in self.dotenv else 60,
            provider=provider,
            negotiation=self.base.negotiation_profile,
            compose_project=self.compose_project,
        )

    def is_gemini(self):
        try:
            return endpoint(self.base.openai_base_url).hostname == GEMINI_HOST
        except ValueError:
            return False

    def ai_status(self, provider):
        if provider == "mock":
            return True, "Mock theo luật, chạy offline."
        settings = self.base
        try:
            if provider == "local":
                endpoint(settings.local_llm_base_url)
                available = configured_text(settings.local_llm_api_key) and configured_text(settings.local_llm_model)
            else:
                if settings.openai_base_url:
                    endpoint(settings.openai_base_url)
                available = (
                    (provider == "gemini") == self.is_gemini()
                    and configured_text(settings.openai_api_key)
                    and configured_text(settings.model_generate)
                    and configured_text(settings.model_classify)
                )
                if provider == "gemini":
                    available = available and all(
                        model.startswith("gemini-") for model in (settings.model_generate, settings.model_classify)
                    )
        except ValueError:
            available = False
        return available, (
            "Đã cấu hình / chưa kiểm chứng kết nối."
            if available
            else "Thiếu key, model hoặc endpoint đúng provider trong .env. Chọn provider đã cấu hình hoặc chọn Mock."
        )

    def validate(self, choices: Choices):
        profile = self.profiles.get(choices.profile)
        if not profile or choices.scenario not in profile["scenarios"]:
            raise LauncherError("Hãy chọn kịch bản Interactive thuộc đúng trạm. Kịch bản Battle dành cho Battle.")
        if choices.policy not in self.policies:
            raise LauncherError(
                "Hãy chọn policy đủ điều kiện Live trong registry; policy thử nghiệm chỉ dành cho Battle."
            )
        if profile["policy"] and choices.policy != profile["policy"]:
            raise LauncherError("Policy của cấu hình trạm được ưu tiên. Chọn policy hiệu lực hiển thị trên Launcher.")

    def settings(self, choices: Choices, database_url: str):
        self.validate(choices)
        return self.base.model_copy(
            update={
                "database_url": database_url,
                "station_profile": choices.profile,
                "interactive_scenario": choices.scenario,
                "live_strategy": choices.policy if choices.policy in FROZEN_LIVE_STRATEGIES else "M3a",
                "live_policy_id": choices.policy if choices.policy in RND_LIVE_POLICY_IDS else "",
                "sim_time_scale": choices.scale,
                "interaction_mode": choices.interaction_mode,
                "llm_provider": "openai" if choices.provider == "gemini" else choices.provider,
                "negotiation_profile": choices.negotiation,
                "openai_base_url": self.base.openai_base_url if choices.provider in {"gemini", "openai"} else "",
                "openai_api_key": self.base.openai_api_key if choices.provider in {"gemini", "openai"} else "",
                "local_llm_api_key": self.base.local_llm_api_key if choices.provider == "local" else "",
            }
        )
