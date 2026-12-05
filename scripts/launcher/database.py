"""Loopback-only checkpoint discovery and explicit, isolated Compose provisioning."""

import json
import re
import secrets
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from urllib.parse import quote
from zoneinfo import ZoneInfo

import psycopg
from alembic.script import ScriptDirectory
from psycopg import sql
from sqlalchemy import inspect, literal_column, select, text
from sqlalchemy.exc import OperationalError, SQLAlchemyError

from scripts.launcher.config import PROJECT, ROOT, LauncherError, atomic_json, host_env, local_url, target_summary
from scripts.launcher.processes import CancelledError, free_port
from src.db.base import Base
from src.db.session import make_engine
from src.models.identity import demo_account_kind
from src.services import repository

ROLE_CHECK = text("""
    SELECT current_database(), current_user, current_schema(),
           pg_get_userbyid((SELECT datdba FROM pg_database WHERE datname = current_database())),
           EXISTS (
               SELECT 1 FROM pg_roles
               WHERE pg_has_role(current_user, oid, 'MEMBER') AND
                   (rolsuper OR rolcreatedb OR rolcreaterole OR rolreplication OR rolbypassrls
                    OR (rolname LIKE 'pg\\_%' AND rolname <> 'pg_database_owner'))
           )
""")
OWNER_CHECK = text("SELECT pg_try_advisory_xact_lock(hashtextextended(current_schema()::text, 701019))")
CREDENTIAL_ACCOUNTS = text("""
    SELECT email, role FROM users
    WHERE account_kind = 'account' AND deleted_at IS NULL AND role IN ('resident', 'operator')
      AND password_hash ~ '^scrypt[$]16384[$]8[$]1[$][A-Za-z0-9_-]{22}[$][A-Za-z0-9_-]{43}$'
    ORDER BY role, email
""")
TARIFF = text("""
    SELECT * FROM tariff_versions
    WHERE tariff_key = 'EVN_EV_CHARGING_LV' AND voltage_category = 'low_voltage' AND status = 'published'
      AND timezone = :timezone AND effective_from <= :day AND (effective_to IS NULL OR effective_to > :day)
""")
RUN_INPUTS = text("SELECT run_inputs FROM runs WHERE run_id = :run_id AND status = 'active'")


class DatabaseUnavailableError(LauncherError):
    """Connection failure, distinct from invalid/unsafe checkpoint."""


@dataclass
class Checkpoint:
    revision: str | None = None
    migrate: bool = False
    used: bool = False
    in_use: bool = False
    catalog: bool = False
    models: list[str] = field(default_factory=list)
    accounts: list[dict] = field(default_factory=list)
    tariff: bool = False
    demo_accounts: list[dict] | None = None

    def counts(self):
        return {role: sum(row["role"] == role for row in self.accounts) for role in ("resident", "operator")}

    def summary(self):
        return {
            "revision": self.revision or "chưa migrate",
            "used": self.used,
            "in_use": self.in_use,
            "catalog": self.catalog,
            "accounts": [
                {**row, "kind": kind}
                for row in (self.accounts if self.demo_accounts is None else self.demo_accounts)
                if (kind := demo_account_kind(row["email"], row["role"]))
            ],
            "counts": self.counts(),
        }


def verify_identity(connection, url):
    db, role, schema, owner, privileged = connection.execute(ROLE_CHECK).one()
    if (db, role, schema, owner, privileged) != (url.database, url.username, "public", url.username, False):
        raise LauncherError("DB phải dùng schema public và role ứng dụng không có quyền quản trị, sở hữu DB riêng.")


def inspect_checkpoint(value, timezone):
    url = local_url(value)
    engine = make_engine(value, dedicated=True)
    try:
        with engine.connect() as connection:
            connection.exec_driver_sql("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
            connection.exec_driver_sql("SET LOCAL statement_timeout = '5s'")
            verify_identity(connection, url)
            in_use = not connection.scalar(OWNER_CHECK)
            inspector = inspect(connection)
            names = set(inspector.get_table_names(schema="public"))
            objects = inspector.get_view_names(schema="public") or inspector.get_materialized_view_names(
                schema="public"
            )
            other_schemas = set(inspector.get_schema_names()) - {"public", "information_schema", "pg_catalog"}
            if other_schemas or objects:
                raise LauncherError("DB có schema hoặc đối tượng ngoài checkpoint. Hãy chọn DB riêng đúng cấu trúc.")
            if not names:
                if in_use or inspector.get_sequence_names(schema="public"):
                    raise LauncherError("Schema rỗng đang được sử dụng hoặc chứa đối tượng lạ. Hãy kiểm tra DB đích.")
                return Checkpoint(migrate=True)
            if names != {*Base.metadata.tables, "alembic_version"}:
                raise LauncherError(
                    "Các bảng PostgreSQL không khớp checkpoint. Hãy dùng DB mới hoặc checkpoint đúng schema."
                )
            versions = set(connection.execute(text("SELECT version_num FROM alembic_version")).scalars())
            heads = set(ScriptDirectory(str(ROOT / "migrations")).get_heads())
            migrate = versions == {"0010"} and not in_use and unused_0010(connection)
            if versions != heads and not migrate:
                raise LauncherError("Revision PostgreSQL không phù hợp. Launcher chỉ nâng 0010 chưa dùng hoặc DB rỗng.")
            used = bool(connection.scalar(text("SELECT EXISTS (SELECT 1 FROM runs)")))
            models = [entry.vehicle_model for entry in repository._published_vehicles(connection)]
            day = datetime.now(ZoneInfo(timezone)).date()
            tariffs = connection.execute(TARIFF, {"day": day, "timezone": timezone}).mappings().all()
            if len(tariffs) > 1:
                raise LauncherError(
                    "Có nhiều bảng giá xuất bản cùng hiệu lực. Hãy kiểm tra checkpoint trước khi Start."
                )
            if tariffs:
                repository._read_tariff_version(connection, tariffs[0]).pin(day, postgres=True)
            accounts = [dict(row) for row in connection.execute(CREDENTIAL_ACCOUNTS).mappings()]
            demo_accounts = [
                dict(row)
                for row in connection.execute(
                    text("""
                    SELECT email, role FROM users WHERE account_kind = 'account' AND deleted_at IS NULL
                    AND role IN ('resident', 'operator') ORDER BY role, email
                """)
                ).mappings()
                if demo_account_kind(row["email"], row["role"])
            ]
            return Checkpoint(
                next(iter(versions)),
                migrate,
                used,
                in_use,
                bool(models and tariffs),
                models,
                accounts,
                bool(tariffs),
                demo_accounts,
            )
    except OperationalError:
        raise DatabaseUnavailableError(
            "Chưa kết nối được PostgreSQL bằng role ứng dụng. Kiểm tra host/cổng, dịch vụ và DATABASE_URL."
        ) from None
    except (SQLAlchemyError, ValueError):
        raise LauncherError(
            "Không xác minh được schema, catalog hoặc quyền PostgreSQL. Kiểm tra checkpoint local."
        ) from None
    finally:
        engine.dispose()


def unused_0010(connection):
    # Match the Alembic 0010 guard. Project a constant because head metadata includes newer columns.
    retained = {
        "vehicle_models",
        "vehicle_model_revisions",
        "tariff_versions",
        "tariff_periods",
        "users",
        "owned_vehicles",
    }
    return not any(
        connection.scalar(select(select(literal_column("1")).select_from(table).exists()))
        for name, table in Base.metadata.tables.items()
        if name not in retained
    )


def active_inputs(value, run_id):
    engine = make_engine(value, dedicated=True)
    try:
        with engine.connect() as connection:
            connection.exec_driver_sql("SET TRANSACTION READ ONLY")
            connection.exec_driver_sql("SET LOCAL statement_timeout = '5s'")
            return connection.scalar(RUN_INPUTS, {"run_id": run_id})
    except SQLAlchemyError:
        raise LauncherError("Không đọc được metadata của run đang hoạt động.") from None
    finally:
        engine.dispose()


class Installations:
    def __init__(self, directory: Path):
        self.directory = directory
        self.selected = directory / "dedicated.json"

    def current(self):
        if not self.selected.exists():
            return None
        try:
            project = json.loads(self.selected.read_text())["project"]
            if not re.fullmatch(r"cp-g81-[a-f0-9]{16}", project):
                raise ValueError
            data = json.loads((self.directory / f"{project}.json").read_text())
            if data["project"] != project or not 1024 <= data["port"] <= 65535:
                raise ValueError
            return data
        except (KeyError, OSError, TypeError, ValueError):
            raise LauncherError("Cấu hình checkpoint riêng trong .local/launcher không hợp lệ.") from None

    def create(self, port):
        free_port("127.0.0.1", port)
        unique = secrets.token_hex(8)
        data = {
            "project": f"cp-g81-{unique}",
            "port": port,
            "database": f"cp_demo_{unique}",
            "admin": f"cp_admin_{unique}",
            "app": f"cp_app_{unique}",
            "admin_password": secrets.token_urlsafe(32),
            "app_password": secrets.token_urlsafe(32),
        }
        atomic_json(self.directory / f"{data['project']}.json", data)
        atomic_json(self.selected, {"project": data["project"]})
        return data

    @staticmethod
    def url(data):
        return f"postgresql+psycopg://{data['app']}:{quote(data['app_password'], safe='')}@127.0.0.1:{data['port']}/{data['database']}"

    def summary(self):
        data = self.current()
        if data is None:
            return {"configured": False}
        return target_summary(self.url(data)) | {"project": data["project"]}


def compose_command(project):
    # Skip auto-loading root .env. Only the fixed service gets the selected values.
    return [
        "docker",
        "compose",
        "--env-file",
        "/dev/null",
        "-f",
        str(ROOT / "docker-compose.yml"),
        "-p",
        project,
        "--profile",
        "showcase",
    ]


def discover_projects(processes, port):
    """Find only already-created Showcase postgres containers for this repo/port."""
    env = host_env()
    ids = processes.capture(
        "Docker project discovery",
        ["docker", "ps", "-a", "--filter", "label=com.docker.compose.service=postgres", "--format", "{{.ID}}"],
        cwd=ROOT,
        env=env,
    ).splitlines()
    matches = {}
    duplicates = set()
    for container in ids:
        if not re.fullmatch(r"[a-f0-9]{12,64}", container):
            continue
        try:
            raw = processes.capture(
                "Docker project metadata",
                [
                    "docker",
                    "inspect",
                    "--format",
                    '{{json (index .Config.Labels "com.docker.compose.project")}} {{json (index .Config.Labels "com.docker.compose.project.config_files")}} {{json .HostConfig.PortBindings}} {{json .State.Status}} {{if .State.Health}}{{.State.Health.Status}}{{end}}',
                    container,
                ],
                cwd=ROOT,
                env=env,
            )
            values = []
            decoder = json.JSONDecoder()
            for _ in range(4):
                value, offset = decoder.raw_decode(raw.lstrip())
                values.append(value)
                raw = raw.lstrip()[offset:]
            name, config_files, bindings, status = values
        except CancelledError:
            raise
        except (LauncherError, ValueError, TypeError):
            continue
        if (
            not isinstance(name, str)
            or not PROJECT.fullmatch(name)
            or not isinstance(config_files, str)
            or Path(config_files).resolve() != ROOT / "docker-compose.yml"
            or bindings != {"5432/tcp": [{"HostIp": "127.0.0.1", "HostPort": str(port)}]}
        ):
            continue
        if name in matches:
            duplicates.add(name)
        matches[name] = {
            "name": name,
            "status": "running" if status == "running" else "stopped",
            "healthy": raw.strip() == "healthy",
        }
    return [matches[name] for name in sorted(matches) if name not in duplicates]


def verify_demo_password(value, role, email, password):
    """Verify a user-supplied secret against the exact local account; never return a hash."""
    from src.services.auth import verify_password

    url = local_url(value)
    engine = make_engine(value, dedicated=True)
    try:
        with engine.connect() as connection:
            connection.exec_driver_sql("SET TRANSACTION READ ONLY")
            connection.exec_driver_sql("SET LOCAL statement_timeout = '5s'")
            verify_identity(connection, url)
            hashed = connection.scalar(
                text("""
                SELECT password_hash FROM users
                WHERE account_kind = 'account' AND deleted_at IS NULL AND role = :role AND email = :email
                  AND password_hash ~ '^scrypt[$]16384[$]8[$]1[$][A-Za-z0-9_-]{22}[$][A-Za-z0-9_-]{43}$'
            """),
                {"role": role, "email": email.lower()},
            )
            if not hashed or not verify_password(password, hashed):
                raise LauncherError("Thông tin demo không khớp tài khoản trong database đã chọn.")
    except SQLAlchemyError:
        raise LauncherError("Không xác minh được tài khoản demo. Kiểm tra kết nối database.") from None
    finally:
        engine.dispose()


def compose_up(processes, project, port, values, *, fresh=False):
    command = compose_command(project)
    env = host_env() | values | {"POSTGRES_PORT": str(port)}
    processes.redact.protect([values.get("POSTGRES_PASSWORD")])
    processes.capture("Docker Compose v2", ["docker", "compose", "version", "--short"], cwd=ROOT, env=env)
    ids = processes.capture(
        "Docker / PostgreSQL", [*command, "ps", "-a", "-q", "postgres"], cwd=ROOT, env=env
    ).splitlines()
    if ids:
        if len(ids) != 1 or not re.fullmatch(r"[a-f0-9]{12,64}", ids[0]):
            raise LauncherError("Compose project phải có đúng một container PostgreSQL.")
        metadata = processes.capture(
            "Docker / PostgreSQL",
            [
                "docker",
                "inspect",
                "--format",
                "{{json .HostConfig.PortBindings}} {{.State.Status}} {{if .State.Health}}{{.State.Health.Status}}{{end}}",
                ids[0],
            ],
            cwd=ROOT,
            env=env,
        )
        bindings, offset = json.JSONDecoder().raw_decode(metadata)
        if bindings != {"5432/tcp": [{"HostIp": "127.0.0.1", "HostPort": str(port)}]}:
            raise LauncherError("Cổng loopback của Compose project không khớp DATABASE_URL. Chọn đúng project và cổng.")
        if metadata[offset:].split() == ["running", "healthy"]:
            return
    elif not fresh:
        raise LauncherError(
            "Không tìm thấy service postgres của project đã chọn. Kiểm tra tên project hoặc dùng DB đang chạy."
        )
    else:
        free_port("127.0.0.1", port)
    processes.run(
        "Docker / PostgreSQL",
        [*command, "up", "-d", "--wait", "--no-recreate", "postgres"],
        cwd=ROOT,
        env=env,
        timeout=180,
    )


def ensure_dedicated(processes, data):
    compose_up(
        processes,
        data["project"],
        data["port"],
        {
            "POSTGRES_USER": data["admin"],
            "POSTGRES_DB": data["database"],
            "POSTGRES_PASSWORD": data["admin_password"],
        },
        fresh=True,
    )
    processes.checkpoint()
    processes.redact.protect([data["app_password"], data["admin_password"]])
    try:
        with psycopg.connect(
            host="127.0.0.1",
            port=data["port"],
            dbname=data["database"],
            user=data["admin"],
            password=data["admin_password"],
            connect_timeout=5,
            cursor_factory=psycopg.ClientCursor,
        ) as connection:
            connection.execute("SET LOCAL statement_timeout = '5s'")
            owner = connection.execute(
                "SELECT pg_get_userbyid(datdba) FROM pg_database WHERE datname=current_database()"
            ).fetchone()[0]
            app_role = connection.execute("SELECT 1 FROM pg_roles WHERE rolname = %s", (data["app"],)).fetchone()
            if owner == data["app"] and app_role:
                return
            has_tables = connection.execute("SELECT 1 FROM pg_tables WHERE schemaname='public' LIMIT 1").fetchone()
            if owner != data["admin"] or app_role or has_tables:
                raise LauncherError(
                    "DB riêng đã có schema hoặc owner ngoài dự kiến. Tạo checkpoint riêng mới để tiếp tục."
                )
            connection.execute(
                sql.SQL("CREATE ROLE {} LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE PASSWORD %s").format(
                    sql.Identifier(data["app"])
                ),
                (data["app_password"],),
            )
            connection.execute(
                sql.SQL("ALTER DATABASE {} OWNER TO {}").format(
                    sql.Identifier(data["database"]), sql.Identifier(data["app"])
                )
            )
    except psycopg.Error:
        raise LauncherError(
            "Không tạo được role ứng dụng cho checkpoint riêng. Kiểm tra Docker và kết nối loopback."
        ) from None
