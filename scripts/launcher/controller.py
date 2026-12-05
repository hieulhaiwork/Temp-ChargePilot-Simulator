"""Serialize launcher operations and gate the real Showcase startup on verified state."""

import json
import re
import sys
import threading
from pathlib import Path

from scripts.launcher.config import (
    BACKEND,
    ROOT,
    WEBSITE,
    Choices,
    LauncherError,
    Start,
    atomic_json,
    backend_env,
    host_env,
    local_url,
    target_summary,
)
from scripts.launcher.database import Installations, active_inputs, compose_up, ensure_dedicated, inspect_checkpoint
from scripts.launcher.processes import CancelledError, Processes, free_port, open_browser
from src.api.run_fence import EXPECTED_RUN_HEADER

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
        self.message = "Chọn cấu hình rồi bấm Start."
        self.database = None
        self.effective = None
        self._active_db = None
        self.ai_tested = set()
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
                "profiles": self.config.profiles,
                "policies": self.config.policies,
                "models": self.config.models,
                "stages": STAGES,
                "existing": target_summary(self.config.base.database_url) | {"project": self.config.compose_project},
                "dedicated": self.installations.summary(),
                "ai": {p: self.config.ai_status(p)[1] for p in ("gemini", "openai", "local", "mock")},
                "asr": self._asr_status(),
                "website": WEBSITE,
            }

    def _asr_status(self):
        settings = self.config.base
        if settings.asr_provider == "gemini":
            return (
                "ASR Gemini đã có Google key / chưa kiểm chứng."
                if (settings.google_api_key and not settings.google_api_key.startswith("sk-"))
                else "ASR Gemini cần GOOGLE_API_KEY riêng."
            )
        if settings.asr_provider == "mock":
            return "ASR mock."
        return (
            "ASR PhoWhisper đã cấu hình / chưa kiểm chứng."
            if settings.local_asr_base_url
            else "ASR PhoWhisper cần endpoint."
        )

    def snapshot(self):
        with self.lock:
            return {
                "phase": self.phase,
                "message": self.message,
                "stages": self.stages.copy(),
                "database": self.database,
                "effective": self.effective,
                "logs": self.processes.recent_logs(),
                "ai_tested": sorted(self.ai_tested),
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
            jobs = {
                "start": self._start,
                "inspect": self._inspect,
                "create": self._create,
                "install": self._install,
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
            self.effective = None
            self._active_db = None
            self.message = "Đã dừng Showcase. PostgreSQL, tài khoản và lịch sử vẫn được giữ."
        self.processes.cancel.clear()
        return "stopped"

    def _restart(self, job):
        request, target = job
        self.processes.stop_all()
        return self._start(request, target=target)

    def _check_tools(self, *, install=False):
        command = [sys.executable, "scripts/dependencies.py"]
        env = host_env() | {"PIP_NO_CACHE_DIR": "1"}
        self._stage("python", "running")
        if install:
            self.processes.run(
                "Cài dependency backend", [*command, "install", "backend"], cwd=ROOT, env=env, timeout=900
            )
        try:
            self.processes.run(
                "Dependency backend", [*command, "check", "backend"], cwd=ROOT, env=env, timeout=60, quiet=True
            )
        except CancelledError:
            raise
        except LauncherError:
            raise LauncherError(
                "Python backend chưa đạt kiểm tra pin. Bấm Cài dependency hoặc chạy scripts/dependencies.py check backend."
            ) from None
        self._stage("python", "success")
        self._stage("node", "running")
        node = self.processes.capture("Node", ["node", "--version"], cwd=ROOT, env=env)
        if not re.fullmatch(r"v22\.\d+\.\d+", node):
            raise LauncherError("Cần Node 22. Chạy nvm use 22 trong WSL rồi mở lại Launcher.")
        self.processes.capture("npm", ["npm", "--version"], cwd=ROOT, env=env)
        if install and not check_lockfile():
            self.processes.run("npm ci", ["npm", "ci"], cwd=ROOT / "frontend", env=env, timeout=900)
        if not check_lockfile():
            raise LauncherError("Dependency frontend chưa khớp package-lock.json. Bấm Cài dependency để chạy npm ci.")
        self._stage("node", "success")

    def _install(self, _):
        self._check_tools(install=True)
        self.message = "Dependency đã sẵn sàng."

    def _create(self, port):
        self._stage("postgres", "running", "Đang tạo installation PostgreSQL riêng.")
        data = self.installations.create(port)
        ensure_dedicated(self.processes, data)
        database = inspect_checkpoint(
            self.installations.url(data), self.config.profiles[self.config.defaults().profile]["timezone"]
        )
        self._stage("postgres", "success", "Checkpoint riêng đã kết nối bằng role ứng dụng.")
        self.database = database.summary() | {"target": "dedicated"}
        self.message = "Checkpoint riêng đã sẵn sàng. Chọn checkpoint này và nhập tài khoản trước khi Start."

    def _resolve_db(self, choices):
        if choices.database == "dedicated":
            installation = self.installations.current()
            if installation is None:
                raise LauncherError("Chọn Tạo checkpoint riêng để cấp installation PostgreSQL trước.")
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
        return result

    def _inspect(self, choices):
        self.config.validate(choices)
        self.database = None
        db = self._read_db(choices, self._choose_db(choices, self._resolve_db(choices)))
        self._stage("postgres", "success", "Kết nối role ứng dụng thành công.")
        self._summarize_db(db)
        self.message = "Đã kiểm tra PostgreSQL."

    def _summarize_db(self, db):
        self._stage("schema", "pending" if db.migrate else "success", db.revision or "Chờ migrate khi Start.")
        self._stage(
            "catalog", "success" if db.catalog else "pending", "Đã xác minh" if db.catalog else "Chưa có đủ catalog."
        )
        counts = db.counts()
        self._stage(
            "accounts",
            "success" if all(counts.values()) else "pending",
            f"Resident {counts['resident']} · Operator {counts['operator']}",
        )

    def _prepare_db(self, request, url, env):
        choices = request.choices
        db = self._read_db(choices, url)
        if db.in_use:
            raise LauncherError(
                "Checkpoint đang có runtime sở hữu. Dừng runtime đó rồi thử lại hoặc dùng checkpoint riêng."
            )
        self._stage("postgres", "success", "PostgreSQL đã xác minh bằng role ứng dụng.")
        self._summarize_db(db)
        missing = {role for role, count in db.counts().items() if not count}
        if db.used and missing:
            self._stage("accounts", "running")
            raise LauncherError(
                "DB đã có run nhưng thiếu credential Resident hoặc Operator. Chọn Tạo checkpoint riêng và giữ DB cũ."
            )
        if db.used and not db.catalog:
            self._stage("catalog", "running")
            raise LauncherError("DB đã có run nhưng thiếu catalog hoặc biểu giá đang hiệu lực. Chọn checkpoint riêng.")
        if missing != {account.role for account in request.accounts}:
            self._stage("accounts", "running")
            raise LauncherError(
                "Kiểm tra số tài khoản trên Launcher và nhập đúng các vai trò còn thiếu. Mỗi mật khẩu phải có 12–256 ký tự và khớp xác nhận."
            )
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
                raise LauncherError("Catalog hoặc biểu giá chưa xuất bản đúng, Launch đã dừng trước khi claim run.")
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
        if not all(db.counts().values()):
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
        if choices.provider == "mock":
            self._stage("ai", "success", "Mock offline. Không có endpoint LLM để kiểm tra.")
            self.message = "Mock chạy theo luật."
            return
        available, message = self.config.ai_status(choices.provider)
        if not available:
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
                raise
            except LauncherError:
                self.ai_tested.discard(choices.provider)
                raise LauncherError(
                    "Kiểm tra chat AI thất bại hoặc hết giờ. Xác minh key, endpoint và model của provider đã chọn."
                ) from None
        self.ai_tested.add(choices.provider)
        self._stage("ai", "success", "Router classify và generate đã nhận phản hồi. ASR có trạng thái riêng.")
        self.message = "Kiểm tra chat AI thành công."

    def _start(self, request: Start, *, target=None):
        choices = request.choices
        self.config.validate(choices)
        with self.lock:
            self._reset_stages()
            self.effective = None
            self._active_db = None
            self.database = None
        for host, port in (("127.0.0.1", 8000), ("127.0.0.1", 3000), ("::1", 3000)):
            free_port(host, port)
        self._check_tools()
        self._stage("ai", "running")
        available, message = self.config.ai_status(choices.provider)
        if not available:
            raise LauncherError(message)
        if choices.provider in self.ai_tested:
            message = "Router classify và generate đã nhận phản hồi khi bấm Kiểm tra AI."
        self._stage("ai", "success", message)
        target = target if target is not None else self._resolve_db(choices)
        url = self._choose_db(choices, target, start=True)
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
            or run.get("local_operator_bootstrap") is not False
            or agent.get("demo_services") is not False
            or info.get("profile") != choices.profile
            or info.get("scenario", {}).get("scenario_id") != choices.scenario
            or info.get("clock_scale") != choices.scale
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
            "profile": choices.profile,
            "scenario": choices.scenario,
            "scale": choices.scale,
            "policy": choices.policy,
            "provider": choices.provider,
            "negotiation": choices.negotiation,
        }
