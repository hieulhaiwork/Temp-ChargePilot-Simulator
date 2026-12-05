"""Serialize launcher operations and gate the real Showcase startup on verified state."""

import base64
import binascii
import json
import re
import secrets
import sys
import tempfile
import threading
from pathlib import Path
from urllib.error import URLError
from urllib.request import Request

from sqlalchemy.exc import SQLAlchemyError

from scripts.launcher.config import (
    BACKEND,
    ROOT,
    WEBSITE,
    Account,
    Choices,
    LauncherError,
    Provision,
    Start,
    atomic_json,
    backend_env,
    configured_text,
    host_env,
    local_url,
    target_summary,
)
from scripts.launcher.database import (
    DatabaseUnavailableError,
    Installations,
    active_inputs,
    compose_up,
    discover_projects,
    ensure_dedicated,
    inspect_checkpoint,
    verify_demo_password,
)
from scripts.launcher.demo_credentials import DemoCredentials
from scripts.launcher.processes import OPENER, CancelledError, Processes, free_port, open_browser
from src.api.run_fence import EXPECTED_RUN_HEADER
from src.models.identity import DEMO_DOMAIN, MAX_ACCOUNT_PASSWORD_LENGTH, MIN_ACCOUNT_PASSWORD_LENGTH, demo_account_kind
from src.services import auth, repository
from src.services.errors import DomainError

STAGES = {
    "python": "Python 3.12 và dependency backend",
    "node": "Node 22, npm và lockfile frontend",
    "postgres": "Docker / kết nối PostgreSQL",
    "schema": "Schema và Alembic revision",
    "catalog": "Danh mục xe và biểu giá",
    "accounts": "Credential Resident và Operator",
    "ai": "Cấu hình chat AI",
    "backend": "Backend và run đang hoạt động",
    "frontend": "Website Interactive Showcase",
}
API = BACKEND + "/api/v1"


def check_lockfile():
    frontend = ROOT / "frontend"
    try:
        expected = json.loads((frontend / "package-lock.json").read_text())["packages"]
        installed = json.loads((frontend / "node_modules/.package-lock.json").read_text())["packages"]
        for key, record in expected.items():
            if not key:
                continue
            actual = installed.get(key)
            if actual is None and record.get("optional"):
                continue
            if (
                actual is None
                or record.get("version") != actual.get("version")
                or record.get("integrity") != actual.get("integrity")
                or not (frontend / key).is_dir()
            ):
                return False
        return (frontend / "node_modules/.bin/next").is_file()
    except (OSError, KeyError, TypeError, ValueError):
        return False


class Controller:
    def __init__(self, config, directory: Path, *, auto_open=True):
        self.config = config
        self.installations = Installations(directory)
        self.preset = directory / "preset.json"
        self.auto_open = auto_open
        self.processes = Processes()
        self.lock = threading.RLock()
        self.worker = None
        self.phase = "idle"
        self.stages = {}
        self.stage_id = None
        self.message = "Chọn cấu hình và kiểm tra hoặc tạo Database trước khi Start."
        self.database = None
        self._database_url = None
        self.effective = None
        self._runtime_config = None
        self._active_db = None
        self.ai_tested = set()
        self.ai_results = {}
        self.asr_results = {}
        self.projects = None
        self.project_message = ""
        self.dependency_report = None
        self.credentials = DemoCredentials(directory)
        self.closed = threading.Event()
        self._protect_settings(config.base)
        self._reset_stages()
        self.watcher = threading.Thread(target=self._watch, daemon=True)
        self.watcher.start()

    def _protect_settings(self, settings):
        try:
            password = local_url(settings.database_url).password if settings.database_url else None
        except (ValueError, LauncherError):
            password = None
        self.processes.redact.protect(
            [
                settings.database_url,
                password,
                settings.openai_api_key,
                settings.openai_base_url,
                settings.google_api_key,
                settings.jwt_secret,
                settings.local_llm_api_key if settings.local_llm_api_key != "local" else None,
                settings.local_llm_base_url,
                settings.seed_users_json,
                self.config.dotenv.get("postgres_password"),
            ]
        )

    def _reset_stages(self):
        self.stages = {key: {"status": "pending", "message": ""} for key in STAGES}
        self.stage_id = None

    def _stage(self, key, status, message=""):
        with self.lock:
            self.stage_id = key
            self.stages[key] = {"status": status, "message": message}
            self.processes.note(STAGES[key], f"{status} {message}".rstrip())

    def _save(self, choices):
        self.config.validate(choices)
        atomic_json(self.preset, choices.model_dump())

    def _load(self):
        try:
            choices = Choices.model_validate_json(self.preset.read_text())
            self.config.validate(choices)
            return choices
        except (OSError, ValueError, LauncherError):
            return self.config.defaults()

    def metadata(self):
        with self.lock:
            return {
                "choices": self._load().model_dump(),
                "password_policy": {"min": MIN_ACCOUNT_PASSWORD_LENGTH, "max": MAX_ACCOUNT_PASSWORD_LENGTH},
                "profiles": self.config.profiles,
                "policies": self.config.policies,
                "policy_labels": self.config.policy_labels,
                "battle_policies": self.config.battle_policies,
                "models": self.config.models,
                "stages": STAGES,
                "existing": target_summary(self.config.base.database_url) | {"project": self.config.compose_project},
                "dedicated": self.installations.summary(),
                "ai": {p: self.config.ai_status(p)[1] for p in ("gemini", "openai", "local", "mock")},
                "ai_configured": {p: self.config.ai_status(p)[0] for p in ("gemini", "openai", "local", "mock")},
                "asr": {p: self._asr_status(p) for p in ("gemini", "openai", "local", "mock")},
                "openai_label": "Custom (OpenAI-compatible)"
                if self.config.base.openai_base_url
                and not self.config.is_gemini()
                and self.config.base.openai_base_url.rstrip("/") != "https://api.openai.com/v1"
                else "OpenAI",
                "environment": {"python": sys.version.split()[0], "venv": sys.prefix, "executable": sys.executable},
                "website": WEBSITE,
            }

    def _asr_provider(self, provider):
        primary = self.config.base.asr_provider
        return "mock" if provider == "mock" and primary == "gemini" else primary

    def _asr_status(self, provider):
        settings = self.config.base
        primary = self._asr_provider(provider)
        if primary == "mock":
            return {"provider": "Mock", "primary": primary, "status": "offline"}
        if primary == "gemini":
            configured = configured_text(settings.google_api_key) and not settings.google_api_key.startswith("sk-")
            return {"provider": "Gemini", "primary": primary, "status": "untested" if configured else "missing"}
        return {
            "provider": "PhoWhisper",
            "primary": primary,
            "status": "untested" if settings.local_asr_base_url else "missing",
        }

    def credential(self, request):
        """CSRF-guarded on-demand operation; password never enters polling or logs."""
        with self.lock:
            if self.phase in {"working", "stopping"}:
                raise LauncherError("Chờ thao tác hiện tại hoàn tất.")
            self.config.validate(request.choices)
            if not demo_account_kind(request.email, request.role):
                raise LauncherError("Launcher chỉ quản lý tài khoản demo.")
            if request.operation == "reset" and (self.phase == "ready" or not request.confirm_reset):
                raise LauncherError("Reset Password cần xác nhận và Stop Showcase trước.")
            target = self._resolve_db(request.choices)
            if self.phase == "ready" and self._db_identity(request.choices, target) != self._active_db:
                raise LauncherError("Chỉ dùng tài khoản của database đang chạy.")
            url, _ = target
            if self._database_url != url or not self.database or self.database["target"] != request.choices.database:
                raise LauncherError("Kiểm tra DB đã chọn trước khi quản lý tài khoản.")
            args = (url, request.role, request.email)
            if request.operation == "reset":
                # Fresh read and a second, atomic owner check inside the repository.
                db = self._read_db(request.choices, url)
                if db.in_use or db.migrate:
                    raise LauncherError("Reset cần DB đã migrate và không có runtime sở hữu.")
                password = secrets.token_urlsafe(12)
                self.processes.redact.protect([password])
                try:
                    repository.reset_demo_password(url, request.role, request.email, auth.hash_password(password))
                except (ValueError, SQLAlchemyError):
                    raise LauncherError("Reset bị từ chối: kiểm tra tài khoản, schema và runtime owner.") from None
                try:
                    self.credentials.store(*args, password)
                except (LauncherError, OSError):
                    # DB commit succeeded. Never leave the user with an unknown new password.
                    return {"reset": True, "stored": False, "password": password}
                return {"reset": True, "stored": True}
            if request.operation == "store":
                secret = request.password.get_secret_value()
                self.processes.redact.protect([secret])
                self.credentials.store(*args, secret)
                return {"stored": True}
            if request.operation == "remove":
                self.credentials.remove(*args)
                return {"removed": True}
            return {"password": self.credentials.reveal(*args)}

    def create_operator(self, request):
        """Explicit admin action in local, CSRF-protected Launcher, never public backend."""
        with self.lock:
            if self.phase in {"working", "stopping", "ready"}:
                raise LauncherError("Stop Showcase trước khi tạo Operator.")
            self.config.validate(request.choices)
            target = self._resolve_db(request.choices)
            url = target[0]
            if self._database_url != url or not self.database or self.database["target"] != request.choices.database:
                raise LauncherError("Kiểm tra DB đã chọn trước khi tạo Operator.")
            if not request.confirm or demo_account_kind(request.email, "operator") != "demo":
                raise LauncherError("Chỉ tạo tài khoản Operator demo và cần xác nhận.")
            db = self._read_db(request.choices, url)
            if db.in_use or db.migrate:
                raise LauncherError("Cần DB đã migrate và không có runtime sở hữu.")
            password = secrets.token_urlsafe(12)
            self.processes.redact.protect([password])
            try:
                repository.create_demo_operator(url, request.email, request.name.strip(), auth.hash_password(password))
            except (ValueError, SQLAlchemyError):
                raise LauncherError("Không tạo được Operator; kiểm tra email trùng và runtime owner.") from None
            # DB committed. Do not lose a generated credential if local storage or refresh fails.
            try:
                self.credentials.store(url, "operator", request.email.lower(), password)
            except (LauncherError, OSError):
                self._read_db_after_account_create(request.choices, url)
                return {"created": True, "stored": False, "password": password}
            self._read_db_after_account_create(request.choices, url)
            return {"created": True, "stored": True}

    def _read_db_after_account_create(self, choices, url):
        try:
            self._read_db(choices, url)
        except LauncherError:
            self.database = None
            self._database_url = None

    def refresh_accounts(self, choices):
        """Read-only refresh of the verified, currently selected checkpoint, even during a run."""
        with self.lock:
            if self.phase in {"working", "stopping"}:
                raise LauncherError("Chờ thao tác hiện tại hoàn tất.")
            self.config.validate(choices)
            target = self._resolve_db(choices)
            if self.phase == "ready" and self._db_identity(choices, target) != self._active_db:
                raise LauncherError("Chỉ làm mới database đang chạy.")
            if self._database_url != target[0] or not self.database or self.database["target"] != choices.database:
                raise LauncherError("Kiểm tra DB đã chọn trước khi Refresh.")
            self._read_db(choices, target[0])
            return {"refreshed": True}

    def snapshot(self):
        with self.lock:
            database = self.database
            if database is not None:
                try:
                    accounts = self.credentials.saved_accounts(self._database_url, database["accounts"])
                except (LauncherError, OSError):
                    accounts = [{**account, "credential_saved": None} for account in database["accounts"]]
                database = {**database, "accounts": accounts}
            return {
                "phase": self.phase,
                "message": self.message,
                "stages": self.stages.copy(),
                "database": database,
                "dedicated": self.installations.summary(),
                "effective": self.effective,
                "logs": self.processes.recent_logs(),
                "ai_tested": sorted(self.ai_tested),
                "ai_results": self.ai_results.copy(),
                "asr_results": self.asr_results.copy(),
                "projects": self.projects,
                "project_message": self.project_message,
                "dependency_report": self.dependency_report,
            }

    def launch(self, action, data=None):
        with self.lock:
            if self.closed.is_set():
                raise LauncherError("Launcher đang đóng.")
            if action == "stop":
                if self.phase in {"working", "stopping"}:
                    self.phase = "stopping"
                    self.processes.cancel.set()
                elif self.phase == "ready":
                    self._schedule(self._stop, None, "stopping")
                return
            if self.phase in {"working", "stopping"}:
                raise LauncherError("Một thao tác đang chạy. Chờ hoàn tất hoặc bấm Stop.")
            if action == "preset":
                self._save(data)
                return
            if action == "restart":
                if self.phase != "ready" or not data.confirm_new_run:
                    raise LauncherError("Restart cần một run đang chạy và xác nhận mở run mới.")
                self.config.validate(data.choices)
                if self.effective and data.choices.interaction_mode != self.effective.get("interaction_mode", "freeze"):
                    raise LauncherError("Muốn đổi Freeze/Continuous, Stop trước rồi Start.")
                if data.accounts:
                    raise LauncherError("Restart chỉ dùng các tài khoản đã provision.")
                available, message = self.config.ai_status(data.choices.provider)
                if not available:
                    raise LauncherError(message)
                try:
                    target = self._resolve_db(data.choices)
                    same_checkpoint = self._db_identity(data.choices, target) == self._active_db
                except (LauncherError, ValueError):
                    same_checkpoint = False
                if not same_checkpoint:
                    raise LauncherError(
                        "Restart chỉ dùng checkpoint đang chạy. Muốn đổi database, Stop trước rồi chọn checkpoint mới."
                    )
                self._schedule(self._restart, (data, target))
                return
            if self.phase == "ready":
                raise LauncherError("Showcase đang chạy. Dùng Stop hoặc Restart.")
            if action == "start" and data.accounts:
                raise LauncherError("Dùng Khởi tạo Demo Accounts trước khi Start.")
            jobs = {
                "start": self._start,
                "initialize-demo": self._initialize_demo,
                "inspect": self._inspect,
                "create": self._create,
                "install": self._install,
                "check-dependencies": self._check_dependencies,
                "discover-projects": self._discover_projects,
                "test-asr": self._test_asr,
                "test-ai": self._test_ai,
            }
            self._schedule(jobs[action], data)

    def _schedule(self, fn, argument, phase="working"):
        self.processes.cancel.clear()
        self.phase = phase
        self.message = "Đang xử lý…" if phase == "working" else "Đang dừng các tiến trình do Launcher mở…"
        self.worker = threading.Thread(target=self._execute, args=(fn, argument), daemon=True)
        self.worker.start()

    def _execute(self, fn, argument):
        try:
            result = fn(argument)
            with self.lock:
                self.processes.checkpoint()
                self.phase = result or "idle"
        except CancelledError:
            self._stop(None)
            with self.lock:
                self.phase = "stopped"
        except Exception as exc:
            self.processes.stop_all()
            with self.lock:
                self.effective = None
                self._active_db = None
                self.message = (
                    str(exc)
                    if isinstance(exc, LauncherError)
                    else (
                        "Thao tác thất bại khi đọc cấu hình hoặc kiểm tra tiến trình. Kiểm tra .env, quyền tệp và nhật ký bước hiện tại."
                    )
                )
                if self.stage_id and self.stages[self.stage_id]["status"] == "running":
                    self._stage(self.stage_id, "error", self.message)
                for key in ("backend", "frontend"):
                    if self.stages[key]["status"] == "success":
                        self._stage(key, "stopped")
                self.phase = "error"

    def _watch(self):
        while not self.closed.wait(0.75):
            with self.lock:
                if self.phase != "ready":
                    continue
                for child, label in self.processes.children.items():
                    if child.poll() is not None:
                        self._schedule(self._died, label, "stopping")
                        break
                previous = self.effective if self.phase == "ready" else None
                launch_config = self._runtime_config
            if previous is not None and launch_config is not None:
                self._refresh_runtime(previous, *launch_config)

    def _refresh_runtime(self, previous, choices, settings):
        """Adopt only a newly verified run from the same owned backend and launch configuration."""
        try:
            with OPENER.open(API + "/demo/capability", timeout=1.5) as response:
                capability = json.load(response)
            run_id = capability.get("run_id")
            status = capability.get("run_status")
            if run_id == previous["run_id"]:
                if status not in {"active", "completed"}:
                    return
                verified = {**previous, "run_status": status}
            elif status == "active":
                req = Request(API + "/status", headers={EXPECTED_RUN_HEADER: run_id or ""})
                with OPENER.open(req, timeout=1.5) as response:
                    agent = json.load(response)
                verified = self._verify_effective(choices, settings, capability, agent)
            else:
                return
        except (OSError, URLError, ValueError, LauncherError, SQLAlchemyError):
            # During reset the authority may temporarily be unavailable. Never adopt an unverified run.
            return
        with self.lock:
            if self.phase != "ready" or self.effective is not previous:
                return
            if verified != previous:
                self.effective = verified
                detail = "đã hoàn tất (Battle vẫn khả dụng)" if status == "completed" else "đang hoạt động"
                self._stage("backend", "success", f"Run {verified['run_id']} {detail}.")

    def _died(self, label):
        raise LauncherError(f"{label} đã thoát. Launcher đã dừng phần còn lại. Kiểm tra nhật ký rồi Start lại.")

    def close(self):
        self.closed.set()
        with self.lock:
            if self.phase in {"working", "stopping"}:
                self.processes.cancel.set()
        if self.worker:
            self.worker.join()
        self.processes.stop_all()

    def _stop(self, _):
        self.processes.stop_all()
        with self.lock:
            for key, stage in self.stages.items():
                if stage["status"] == "running" or key in {"backend", "frontend"}:
                    self._stage(key, "stopped")
            if self.database and self.database["in_use"] and self._database_url:
                try:
                    choices = self.config.defaults().model_copy(update={"database": self.database["target"]})
                    self._read_db(choices, self._database_url)
                except LauncherError:
                    self.database = None
                    self._database_url = None
            self.effective = None
            self._active_db = None
            self.message = "Đã dừng Showcase. PostgreSQL, tài khoản và lịch sử vẫn được giữ."
        self.processes.cancel.clear()
        return "stopped"

    def _restart(self, job):
        request, target = job
        self.processes.stop_all()
        return self._start(request, target=target)

    def _check_tools(self, *, install=False, report_only=False):
        command = [sys.executable, "scripts/dependencies.py"]
        env = host_env() | {"PIP_NO_CACHE_DIR": "1"}
        missing, blockers = [], []
        self._stage("python", "running")
        try:
            try:
                self.processes.run("Dependency backend", [*command, "check", "backend"], cwd=ROOT, env=env, timeout=60)
            except CancelledError:
                raise
            except LauncherError:
                if not install:
                    raise
                self.processes.run(
                    "Cài dependency backend", [*command, "install", "backend"], cwd=ROOT, env=env, timeout=900
                )
                self.processes.run("Dependency backend", [*command, "check", "backend"], cwd=ROOT, env=env, timeout=60)
            self._stage("python", "success", sys.version.split()[0])
        except CancelledError:
            raise
        except LauncherError:
            missing.append("Backend dependencies")
            self._stage("python", "error", "Backend chưa khớp manifest; xem nhật ký package.")

        self._stage("node", "running")
        try:
            node = self.processes.capture("Node", ["node", "--version"], cwd=ROOT, env=env)
            if not re.fullmatch(r"v22\.\d+\.\d+", node):
                raise LauncherError("Cần Node 22. Chạy nvm use 22 rồi mở lại Launcher.")
            self.processes.capture("npm", ["npm", "--version"], cwd=ROOT, env=env)
        except CancelledError:
            raise
        except LauncherError as exc:
            blockers.append("Node 22 / npm")
            self._stage("node", "error", str(exc))
        else:
            if install and not check_lockfile():
                self.processes.run("npm ci", ["npm", "ci"], cwd=ROOT / "frontend", env=env, timeout=900)
            if not check_lockfile():
                missing.append("Frontend dependencies")
                self._stage("node", "error", "Frontend chưa khớp package-lock.json.")
            else:
                self._stage("node", "success", node)
        self.dependency_report = {"missing": missing, "blockers": blockers}
        if (missing or blockers) and not report_only:
            raise LauncherError("Dependency chưa đạt. Dùng Check Dependencies và xem nhật ký.")
        self.message = (
            "Dependency đã sẵn sàng." if not (missing or blockers) else "Kiểm tra hoàn tất; có dependency chưa đạt."
        )

    def _check_dependencies(self, _):
        self.dependency_report = None
        self._check_tools(report_only=True)

    def _install(self, _):
        self.dependency_report = None
        self._check_tools(install=True)

    def _discover_projects(self, _):
        target = target_summary(self.config.base.database_url)
        self.project_message = ""
        if not target.get("configured"):
            self.projects = []
            self.project_message = "Chưa có DATABASE_URL loopback."
            return
        try:
            self.projects = discover_projects(self.processes, target["port"])
        except CancelledError:
            raise
        except LauncherError:
            self.projects = []
            self.project_message = "Docker chưa sẵn sàng. Có thể dùng PostgreSQL đang chạy bên ngoài Docker."
        else:
            if not self.projects:
                self.project_message = "Không có project PostgreSQL của repo này khớp cổng database."
        self.message = "Đã kiểm tra danh sách Compose project."

    def _create(self, port):
        self._stage("postgres", "running", "Đang tạo installation PostgreSQL riêng.")
        with self.lock:
            self.database = None
            self._database_url = None
        data = self.installations.create(port)
        ensure_dedicated(self.processes, data)
        choices = self.config.defaults().model_copy(
            update={"database": "dedicated", "compose_project": data["project"], "start_compose": False}
        )
        self._initialize_demo(choices, url=self.installations.url(data))
        self.message = "Database mới đã sẵn sàng. Hai tài khoản demo ở tab Demo Accounts."

    def _resolve_db(self, choices):
        if choices.database == "dedicated":
            installation = self.installations.current()
            if installation is None:
                raise LauncherError("Chọn New Database và bấm Tạo Database trước.")
            if choices.compose_project and choices.compose_project != installation["project"]:
                raise LauncherError("Compose project không khớp checkpoint riêng đã chọn.")
            return self.installations.url(installation), installation
        url = self.config.base.database_url
        try:
            local_url(url)
        except (ValueError, LauncherError):
            raise LauncherError("Đặt DATABASE_URL loopback hợp lệ trong .env hoặc chọn Tạo checkpoint riêng.") from None
        return url, None

    @staticmethod
    def _db_identity(choices, target):
        url, installation = target
        parsed = local_url(url)
        compose = (
            installation["project"] if installation else choices.compose_project if choices.start_compose else None
        )
        return choices.database, parsed.host, parsed.port or 5432, parsed.database, parsed.username, compose

    def _choose_db(self, choices, target, *, start=False):
        self._stage("postgres", "running")
        url, installation = target
        if start and installation:
            ensure_dedicated(self.processes, installation)
        elif start and choices.start_compose:
            projects = discover_projects(self.processes, local_url(url).port or 5432)
            if choices.compose_project not in {p["name"] for p in projects}:
                raise LauncherError(
                    "Project đã chọn không còn khớp repository và cổng DATABASE_URL. Làm mới danh sách."
                )
            values = {
                key.upper(): self.config.dotenv[key]
                for key in ("postgres_user", "postgres_db", "postgres_password")
                if key in self.config.dotenv
            }
            compose_up(self.processes, choices.compose_project, local_url(url).port or 5432, values)
        self._protect_settings(self.config.settings(choices, url))
        return url

    def _read_db(self, choices, url):
        timezone = self.config.profiles[choices.profile]["timezone"]
        result = inspect_checkpoint(url, timezone)
        with self.lock:
            self.database = result.summary() | {"target": choices.database}
            self._database_url = url
        return result

    def _inspect(self, choices):
        self.config.validate(choices)
        with self.lock:
            self.database = None
            self._database_url = None
        target = self._resolve_db(choices)
        try:
            db = self._read_db(choices, self._choose_db(choices, target))
        except DatabaseUnavailableError:
            if not (choices.start_compose or target[1] is not None):
                raise
            db = self._read_db(choices, self._choose_db(choices, target, start=True))
        self._stage("postgres", "success", "Kết nối role ứng dụng thành công.")
        self._summarize_db(db)
        self.message = "Đã kiểm tra PostgreSQL."

    def _summarize_db(self, db):
        self._stage(
            "schema",
            "pending" if db.migrate else "success",
            db.revision or "Chờ chuẩn bị schema khi Khởi tạo Demo Accounts.",
        )
        self._stage(
            "catalog", "success" if db.catalog else "pending", "Đã xác minh" if db.catalog else "Chưa có đủ catalog."
        )
        counts = db.counts()
        self._stage(
            "accounts",
            "success" if all(counts.values()) else "pending",
            f"Resident {counts['resident']} · Operator {counts['operator']}",
        )

    def _connect_for_prepare(self, choices, target):
        url = self._choose_db(choices, target)
        if choices.start_compose or target[1] is not None:
            try:
                self._read_db(choices, url)
            except DatabaseUnavailableError:
                url = self._choose_db(choices, target, start=True)
        return url

    def _initialize_demo(self, choices: Choices, *, url=None):
        self.config.validate(choices)
        # Existing Database remains read-only until this explicit operation.
        if url is None:
            target = self._resolve_db(choices)
            if self._database_url != target[0] or not self.database or self.database["target"] != choices.database:
                raise LauncherError("Kiểm tra DB trước khi khởi tạo tài khoản demo.")
            url = target[0]
        self._protect_settings(self.config.settings(choices, url))
        db = self._read_db(choices, url)
        if db.used or db.in_use:
            raise LauncherError("Chỉ khởi tạo demo trên DB chưa có run và không có runtime sở hữu.")
        accounts = []
        models = db.models or [model["id"] for model in self.config.models]
        for role, count in db.counts().items():
            if not count:
                password = secrets.token_urlsafe(12)
                self.processes.redact.protect([password])
                accounts.append(
                    Account(
                        role=role,
                        email=f"{role}@{DEMO_DOMAIN}",
                        name=f"Demo {role.title()}",
                        password=password,
                        confirm=password,
                        remember=True,
                        model="VINFAST_VF3_P001" if role == "resident" and "VINFAST_VF3_P001" in models else None,
                    )
                )
        if not accounts:
            raise LauncherError("DB đã đủ vai trò Resident và Operator; không tạo trùng.")
        env = backend_env(self.config.settings(choices, url))
        self._prepare_db(
            Provision(choices=choices, accounts=accounts),
            url,
            env | {"OPENAI_API_KEY": "", "GOOGLE_API_KEY": "", "LOCAL_LLM_API_KEY": "", "JWT_SECRET": ""},
        )
        self.message = "Đã khởi tạo tài khoản còn thiếu. Xem tab Demo Accounts."

    def _prepare_db(self, request: Start | Provision, url, env):
        choices = request.choices
        provisioning = isinstance(request, Provision)
        db = self._read_db(choices, url)
        if db.in_use:
            raise LauncherError(
                "Checkpoint đang có runtime sở hữu. Dừng runtime đó rồi thử lại hoặc dùng checkpoint riêng."
            )
        self._stage("postgres", "success", "PostgreSQL đã xác minh bằng role ứng dụng.")
        self._summarize_db(db)
        missing = {role for role, count in db.counts().items() if not count}
        if provisioning and db.used:
            raise LauncherError("DB đã có run; không tạo thêm tài khoản demo. Chọn New Database để giữ nguyên DB cũ.")
        if db.used and missing:
            self._stage("accounts", "running")
            raise LauncherError(
                "DB đã có run nhưng thiếu credential Resident hoặc Operator. Chọn New Database và giữ DB cũ."
            )
        if db.used and not db.catalog:
            self._stage("catalog", "running")
            raise LauncherError("DB đã có run nhưng thiếu catalog hoặc biểu giá đang hiệu lực. Chọn New Database.")
        requested = {account.role for account in request.accounts}
        if provisioning:
            if not requested or not requested <= missing:
                raise LauncherError("Khởi tạo Demo Accounts chỉ tạo các vai trò còn thiếu. Kiểm tra DB và chọn lại.")
        elif requested or missing:
            self._stage("accounts", "running")
            raise LauncherError("Start không tạo tài khoản. Dùng Khởi tạo Demo Accounts để có cả Resident và Operator.")
        available = db.models or [model["id"] for model in self.config.models]
        if request.accounts:
            self._stage("accounts", "running")
        self._validate_accounts(request, db, available)
        if db.migrate:
            self._stage("schema", "running")
            self.processes.run(
                "Alembic upgrade head",
                [sys.executable, "-m", "alembic", "upgrade", "head"],
                cwd=ROOT,
                env=env,
                timeout=120,
            )
            db = self._read_db(choices, url)
            if db.migrate:
                raise LauncherError("Alembic kết thúc nhưng DB chưa tại head.")
            if db.in_use or db.used or missing != {role for role, count in db.counts().items() if not count}:
                raise LauncherError("Checkpoint đã thay đổi trong lúc migrate. Kiểm tra lại DB trước khi Start.")
        self._stage("schema", "success", db.revision)
        if not db.catalog:
            self._stage("catalog", "running")
            command = [sys.executable, "scripts/seed_catalog.py"]
            if db.models:
                command += ["--only", "tariff"]
            elif db.tariff:
                command += ["--only", "vehicles"]
            self.processes.run("Seed catalog", command, cwd=ROOT, env=env, timeout=90)
            db = self._read_db(choices, url)
            if not db.catalog:
                raise LauncherError("Catalog hoặc biểu giá chưa xuất bản đúng. Chưa khởi chạy sản phẩm.")
            if db.in_use or db.used or missing != {role for role, count in db.counts().items() if not count}:
                raise LauncherError("Checkpoint đã thay đổi khi seed catalog. Kiểm tra DB trước khi tiếp tục.")
        self._stage("catalog", "success", "Đã xác minh danh mục xe và biểu giá có hiệu lực.")
        if request.accounts:
            self._stage("accounts", "running")
            self._validate_accounts(request, db, db.models)
            manifest = [
                {
                    "role": a.role,
                    "email": a.email,
                    "display_name": a.name,
                    "vehicle_model": a.model,
                    "password": a.password.get_secret_value(),
                }
                for a in request.accounts
            ]
            self.processes.run(
                "Seed tài khoản",
                [sys.executable, "scripts/seed_demo_accounts.py"],
                cwd=ROOT,
                env=env | {"SEED_USERS_JSON": json.dumps(manifest)},
                timeout=90,
                quiet=True,
            )
            db = self._read_db(choices, url)
            if any({"role": a.role, "email": a.email.lower()} not in db.accounts for a in request.accounts):
                raise LauncherError("Seed kết thúc nhưng chưa xác minh được credential mới. Run chưa được khởi động.")
            for account in request.accounts:
                # Verify all submitted passwords, not just remembered ones (create-only CLI may encounter an existing identity).
                verify_demo_password(url, account.role, account.email, account.password.get_secret_value())
                if account.remember:
                    try:
                        self.credentials.store(url, account.role, account.email, account.password.get_secret_value())
                    except (LauncherError, OSError):
                        self.processes.note(
                            "Demo Accounts",
                            "Đã tạo tài khoản nhưng chưa lưu được mật khẩu cục bộ; hãy Reset Password trong tab Demo Accounts.",
                        )
        if not provisioning and not all(db.counts().values()):
            raise LauncherError("Cần ít nhất một Resident và một Operator có credential trước khi Start.")
        self._summarize_db(db)

    def _validate_accounts(self, request, db, available):
        for account in request.accounts:
            if not account.name.strip() or (account.model and account.model not in available):
                raise LauncherError("Tên tài khoản và mã xe canonical phải hợp lệ với catalog của checkpoint.")
            if any(row["email"] == account.email.lower() for row in db.accounts):
                raise LauncherError("Email đã tồn tại. Dùng email khác cho vai trò còn thiếu.")
            self.processes.redact.protect([account.password.get_secret_value()])

    def _test_ai(self, choices):
        self.config.validate(choices)
        self._stage("ai", "running")
        self.ai_tested.discard(choices.provider)
        self.ai_results[choices.provider] = "checking"
        if choices.provider == "mock":
            self.ai_results[choices.provider] = "offline"
            self._stage("ai", "success", "Mock offline. Không có endpoint LLM để kiểm tra.")
            self.message = "Mock chạy theo luật."
            return
        available, message = self.config.ai_status(choices.provider)
        if not available:
            self.ai_results[choices.provider] = "missing"
            raise LauncherError(message)
        settings = self.config.settings(choices, "")
        for task in ("classify", "generate"):
            try:
                self.processes.run(
                    "Kiểm tra chat AI",
                    [sys.executable, "-m", "scripts.launcher.ai_probe", task],
                    cwd=ROOT,
                    env=backend_env(settings),
                    timeout=min(45, settings.llm_timeout_seconds + 5),
                    quiet=True,
                )
            except CancelledError:
                self.ai_results[choices.provider] = "untested"
                raise
            except LauncherError:
                self.ai_results[choices.provider] = "failed"
                self.ai_tested.discard(choices.provider)
                raise LauncherError(
                    "Kiểm tra chat AI thất bại hoặc hết giờ. Xác minh key, endpoint và model của provider đã chọn."
                ) from None
        self.ai_tested.add(choices.provider)
        self.ai_results[choices.provider] = "connected"
        self._stage("ai", "success", "Router classify và generate đã nhận phản hồi. ASR có trạng thái riêng.")
        self.message = "Kiểm tra chat AI thành công."

    def _test_asr(self, request):
        choices = request.choices
        status = self._asr_status(choices.provider)["status"]
        primary = self._asr_provider(choices.provider)
        if status in {"offline", "missing"}:
            raise LauncherError("ASR đang offline hoặc thiếu cấu hình.")
        from src.services.speech import _clean_mime

        try:
            audio = base64.b64decode(request.audio_base64, validate=True)
            mime = _clean_mime(request.mime_type)
            if not audio or len(audio) > 256 * 1024:
                raise ValueError
        except (ValueError, binascii.Error, DomainError):
            # DomainError for MIME is intentionally converted to a safe fixed message.
            raise LauncherError("Chọn đoạn âm thanh hỗ trợ, tối đa 256 KiB.") from None
        self.asr_results[primary] = "checking"
        settings = self.config.settings(choices, "")
        try:
            with tempfile.NamedTemporaryFile(mode="wb", dir=self.preset.parent) as sample:
                sample.write(audio)
                sample.flush()
                self.processes.run(
                    "Kiểm tra ASR",
                    [sys.executable, "-m", "scripts.launcher.ai_probe", "asr", sample.name, mime],
                    cwd=ROOT,
                    env=backend_env(settings),
                    timeout=min(130, settings.asr_timeout_seconds * 4 + 5),
                    quiet=True,
                )
        except CancelledError:
            self.asr_results[primary] = "untested"
            raise
        except (LauncherError, OSError):
            self.asr_results[primary] = "failed"
            raise LauncherError("Kiểm tra ASR thất bại. Xác minh key/endpoint/model và đoạn âm thanh.") from None
        self.asr_results[primary] = "connected"
        self.message = "ASR chính đã nhận dạng được âm thanh (không dùng fallback)."

    def _start(self, request: Start, *, target=None):
        choices = request.choices
        self.config.validate(choices)
        with self.lock:
            self._reset_stages()
            self.effective = None
            self._active_db = None
            self.database = None
            self._database_url = None
        for host, port in (("127.0.0.1", 8000), ("127.0.0.1", 3000), ("::1", 3000)):
            free_port(host, port)
        self._check_tools()
        self._stage("ai", "running")
        available, message = self.config.ai_status(choices.provider)
        if not available:
            raise LauncherError(message)
        if choices.provider in self.ai_tested:
            message = "Router classify và generate đã nhận phản hồi khi bấm Kiểm tra AI."
        self._stage(
            "ai", "success" if choices.provider == "mock" or choices.provider in self.ai_tested else "pending", message
        )
        target = target if target is not None else self._resolve_db(choices)
        url = self._connect_for_prepare(choices, target)
        settings = self.config.settings(choices, url)
        env = backend_env(settings)
        self._prepare_db(
            request, url, env | {"OPENAI_API_KEY": "", "GOOGLE_API_KEY": "", "LOCAL_LLM_API_KEY": "", "JWT_SECRET": ""}
        )
        self._stage("backend", "running")
        free_port("127.0.0.1", 8000)
        backend = self.processes.spawn(
            "Backend",
            [
                sys.executable,
                "-m",
                "uvicorn",
                "src.main:app",
                "--host",
                "127.0.0.1",
                "--port",
                "8000",
                "--workers",
                "1",
                "--no-proxy-headers",
            ],
            cwd=ROOT,
            env=env,
        )
        self.processes.wait_http(
            backend,
            BACKEND + "/ready",
            75,
            json_response=True,
            predicate=lambda data: (
                data.get("status") == "ok"
                and all(data.get("checks", {}).get(key) == "ok" for key in ("config", "database", "run"))
            ),
        )
        run = self.processes.wait_http(backend, API + "/demo/capability", 10, json_response=True)
        agent = self.processes.wait_http(
            backend,
            API + "/status",
            10,
            json_response=True,
            headers={EXPECTED_RUN_HEADER: run.get("run_id") or ""},
        )
        effective = self._verify_effective(choices, settings, run, agent)
        self._stage("backend", "success", f"Run {effective['run_id']} đang hoạt động.")
        self._stage("frontend", "running")
        free_port("127.0.0.1", 3000)
        free_port("::1", 3000)
        frontend = self.processes.spawn(
            "Frontend",
            ["npm", "run", "dev", "--", "--hostname", "localhost", "--port", "3000"],
            cwd=ROOT / "frontend",
            env=host_env()
            | {
                "NEXT_PUBLIC_API_URL": BACKEND,
                "NEXT_PUBLIC_WS_URL": "ws://127.0.0.1:8000",
                "NEXT_TELEMETRY_DISABLED": "1",
            },
        )
        self.processes.wait_http(frontend, WEBSITE, 120)
        self.processes.wait_http(
            backend,
            API + "/demo/capability",
            5,
            json_response=True,
            predicate=lambda data: data.get("run_id") == effective["run_id"] and data.get("run_status") == "active",
        )
        self._stage("frontend", "success", "Website trả về HTTP 200.")
        self._save(choices)
        self.processes.checkpoint()
        if self.auto_open:
            open_browser(WEBSITE)
        with self.lock:
            self.processes.checkpoint()
            self.effective = effective
            self._runtime_config = (choices, settings)
            self._active_db = self._db_identity(choices, target)
            self.message = f"Showcase đang chạy. Mở {WEBSITE} để đăng nhập."
        return "ready"

    def _verify_effective(self, choices, settings, run, agent):
        run_id = run.get("run_id", "")
        llm = agent.get("llm", {})
        model = settings.local_llm_model if settings.llm_provider == "local" else settings.model_generate
        info = (
            active_inputs(settings.database_url, run_id)
            if isinstance(run_id, str) and re.fullmatch(r"[a-f0-9]{32}", run_id)
            else None
        )
        if (
            not info
            or run.get("run_status") != "active"
            or run.get("live_profile") != choices.profile
            or run.get("interaction_mode") != choices.interaction_mode
            or run.get("local_operator_bootstrap") is not False
            or agent.get("demo_services") is not False
            or info.get("profile") != choices.profile
            or info.get("scenario", {}).get("scenario_id") != choices.scenario
            or info.get("clock_scale") != choices.scale
            or info.get("interaction_mode") != choices.interaction_mode
            or info.get("policy_id") != choices.policy
            or llm.get("provider") != settings.llm_provider
            or (choices.provider != "mock" and llm.get("model") != model)
            or (choices.provider == "local" and llm.get("base_url") != settings.local_llm_base_url)
            or (choices.provider in {"gemini", "openai"} and llm.get("model_classify") != settings.model_classify)
        ):
            raise LauncherError(
                "Metadata thực của runtime khác lựa chọn Launcher. Kiểm tra cấu hình trạm, policy, đồng hồ và provider."
            )
        return {
            "run_id": run_id,
            "run_status": "active",
            "profile": choices.profile,
            "scenario": choices.scenario,
            "scale": choices.scale,
            "interaction_mode": choices.interaction_mode,
            "policy": choices.policy,
            "provider": choices.provider,
            "negotiation": choices.negotiation,
        }
