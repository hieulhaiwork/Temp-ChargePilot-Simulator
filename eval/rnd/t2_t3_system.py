# Provenance: SHOWCASE_RND_INTEGRATION Foundation harness (contract SRC-1.0, eval/rnd/CONTRACT_SRC-1.0.md).
"""T2 system + T3 business harness — contract SRC-1.0.

Starts the real backend (uvicorn, 1 worker) of one environment against its own PostgreSQL product database, drives it over
HTTP with Resident/Operator accounts and records latency, concurrency, DB consistency, restart recovery and business
scenario outcomes. Measurement-only: no application file is modified. Secrets (DB/account passwords, JWT secret) are read
from the environment's private run directory and never written to evidence.

  python t2_t3_system.py --env-dir D:/VIN/SHOWCASE_RND_ENV/baseline --root <worktree> --pg-port 55441 --db <name>
         --api-port 18101 --label A --out-dir <evidence dir> [--provision]
"""

import argparse
import asyncio
import json
import math
import os
import secrets
import signal
import statistics
import subprocess
import time
from datetime import datetime, timedelta
from pathlib import Path
from urllib.parse import quote_plus

import httpx

N_RES = 60
MODELS = ["VINFAST_VF3_P001", "VINFAST_VF8_P001", "VINFAST_VF9_P001"]


def _git_state(path):
    def git(*args):
        r = subprocess.run(["git", "-C", str(path), *args], capture_output=True, text=True, encoding="utf-8")
        return r.stdout.strip() if r.returncode == 0 else None

    return {"commit": git("rev-parse", "HEAD"), "dirty_files": len((git("status", "--porcelain") or "").splitlines())}


def pct(values, q):
    if not values:
        return None
    s = sorted(values)
    k = (len(s) - 1) * q
    lo, hi = math.floor(k), math.ceil(k)
    return s[lo] + (s[hi] - s[lo]) * (k - lo)


def summ(values):
    return {
        "n": len(values),
        "p50": pct(values, 0.5),
        "p95": pct(values, 0.95),
        "max": max(values) if values else None,
        "mean": statistics.fmean(values) if values else None,
    }


class Env:
    def __init__(self, a):
        self.a = a
        self.dir = Path(a.env_dir)
        self.run = self.dir / "run"
        app_pw = (self.run / "pg_app.pw").read_text().strip()
        self.db_url = f"postgresql+psycopg://chargepilot_app:{quote_plus(app_pw)}@127.0.0.1:{a.pg_port}/{a.db}"
        self.libpq = f"host=127.0.0.1 port={a.pg_port} dbname={a.db} user=chargepilot_app password={app_pw}"
        users_file = self.run / "demo_users.json"
        if not users_file.exists():
            users = [
                {
                    "email": "operator@rnd-bench.invalid",
                    "password": secrets.token_urlsafe(18),
                    "role": "operator",
                    "display_name": "Operator bench",
                }
            ]
            for i in range(N_RES):
                users.append(
                    {
                        "email": f"resident{i:02d}@rnd-bench.invalid",
                        "password": secrets.token_urlsafe(18),
                        "role": "resident",
                        "display_name": f"Resident {i:02d}",
                        "vehicle_model": MODELS[i % len(MODELS)],
                    }
                )
            users_file.write_text(json.dumps(users))
        self.users = json.loads(users_file.read_text())
        jwt_file = self.run / "jwt.secret"
        if not jwt_file.exists():
            jwt_file.write_text(secrets.token_urlsafe(48))
        self.jwt = jwt_file.read_text().strip()
        self.base = f"http://127.0.0.1:{a.api_port}"
        self.token_cache = {}
        self.rate_limited_waits = 0

    def environ(self, extra=None):
        keep = {
            k: v
            for k, v in os.environ.items()
            if k.upper()
            in {
                "PATH",
                "SYSTEMROOT",
                "WINDIR",
                "TEMP",
                "TMP",
                "USERPROFILE",
                "COMSPEC",
                "PATHEXT",
                "LOCALAPPDATA",
                "APPDATA",
                "PROGRAMDATA",
                "NUMBER_OF_PROCESSORS",
                "PROCESSOR_ARCHITECTURE",
                "HOMEDRIVE",
                "HOMEPATH",
            }
        }
        keep.update(
            {
                "PYTHONIOENCODING": "utf-8",
                "G7_ISOLATED_CHECKPOINT": "true",
                "APP_ENV": "development",
                "CHARGEPILOT_DEMO_ENABLED": "1",
                "APP_HOST": "127.0.0.1",
                "APP_PORT": str(self.a.api_port),
                "LOCAL_OPERATOR_BOOTSTRAP": "false",
                "CORS_ORIGINS": f"http://localhost:{self.a.fe_port}",
                "STATION_PROFILE": "hybrid_9port",
                "INTERACTIVE_SCENARIO": "typical_day",
                "LIVE_STRATEGY": "M3a",
                "SIM_TIME_SCALE": str(self.a.time_scale),
                "CONTROL_LOOP_ENABLED": "true",
                "AGENT_DEMO_SERVICES": "false",
                "NEGOTIATION_PROFILE": "default",
                "LLM_PROVIDER": "mock",
                "ASR_PROVIDER": "mock",
                "LANGCHAIN_TRACING_V2": "false",
                "LANGSMITH_TRACING": "false",
                "OPENAI_API_KEY": "",
                "GOOGLE_API_KEY": "",
                "DATABASE_URL": self.db_url,
                "JWT_SECRET": self.jwt,
                "STATION_ENGINE": "hybrid",
            }
        )
        if extra:
            keep.update(extra)
        return keep


def py(env: Env):
    return str(Path(env.dir) / "venv" / "Scripts" / "python.exe")


def provision(env: Env, log):
    root = env.a.root
    for cmd in ([py(env), "-m", "alembic", "upgrade", "head"], [py(env), "scripts/seed_catalog.py"]):
        r = subprocess.run(cmd, cwd=root, env=env.environ(), capture_output=True, text=True, encoding="utf-8")
        log.append({"cmd": " ".join(cmd[1:]), "exit": r.returncode, "tail": (r.stdout + r.stderr)[-800:]})
        if r.returncode:
            raise SystemExit(f"provision failed: {cmd}")
    r = subprocess.run(
        [py(env), "scripts/seed_demo_accounts.py"],
        cwd=root,
        env=env.environ({"SEED_USERS_JSON": json.dumps(env.users)}),
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    log.append(
        {
            "cmd": "scripts/seed_demo_accounts.py (users from private file)",
            "exit": r.returncode,
            "tail": (r.stdout + r.stderr)[-400:],
        }
    )
    if r.returncode:
        raise SystemExit("seed accounts failed")


class Backend:
    def __init__(self, env: Env, tag):
        self.env, self.tag = env, tag
        self.proc = None
        self.log = Path(env.dir) / "logs" / f"uvicorn_{tag}.log"

    async def start(self):
        flags = subprocess.CREATE_NEW_PROCESS_GROUP if os.name == "nt" else 0
        self.fh = self.log.open("w", encoding="utf-8")
        t0 = time.perf_counter()
        self.proc = subprocess.Popen(
            [
                py(self.env),
                "-m",
                "uvicorn",
                "src.main:app",
                "--host",
                "127.0.0.1",
                "--port",
                str(self.env.a.api_port),
                "--workers",
                "1",
                "--no-proxy-headers",
            ],
            cwd=self.env.a.root,
            env=self.env.environ(),
            stdout=self.fh,
            stderr=subprocess.STDOUT,
            creationflags=flags,
        )
        async with httpx.AsyncClient(base_url=self.env.base, timeout=5) as c:
            for _ in range(900):
                if self.proc.poll() is not None:
                    raise RuntimeError(f"backend exited {self.proc.returncode}; see {self.log}")
                try:
                    r = await c.get("/ready")
                    if r.status_code == 200:
                        return (time.perf_counter() - t0) * 1000
                except httpx.HTTPError:
                    pass
                await asyncio.sleep(0.2)
        raise RuntimeError("backend not ready")

    def resources(self):
        if not self.proc:
            return None
        # The venv python.exe is a launcher; the backend runs in its child process. Measure launcher + children.
        pid = self.proc.pid
        ps = (
            f"$ids=@({pid})+@(Get-CimInstance Win32_Process -Filter 'ParentProcessId={pid}' | ForEach-Object {{$_.ProcessId}}); "
            "Get-Process -Id $ids | Select-Object Id,@{n='cpu_s';e={$_.CPU}},"
            "@{n='ws_mb';e={[math]::Round($_.WorkingSet64/1MB,1)}},"
            "@{n='peak_ws_mb';e={[math]::Round($_.PeakWorkingSet64/1MB,1)}} | ConvertTo-Json"
        )
        r = subprocess.run(["powershell", "-NoProfile", "-Command", ps], capture_output=True, text=True)
        try:
            return json.loads(r.stdout)
        except json.JSONDecodeError:
            return None

    def stop(self, graceful=True):
        if not self.proc or self.proc.poll() is not None:
            return
        if graceful and os.name == "nt":
            self.proc.send_signal(signal.CTRL_BREAK_EVENT)
        else:
            self.proc.terminate()
        try:
            self.proc.wait(timeout=30)
        except subprocess.TimeoutExpired:
            self.proc.kill()
            self.proc.wait()
        self.fh.close()


class Api:
    def __init__(self, env: Env):
        self.env = env
        self.c = httpx.AsyncClient(base_url=env.base, timeout=180)
        self.run_id = None
        self.tokens = {}
        self.trace = []

    async def capability(self):
        cap = (await self.c.get("/api/v1/demo/capability")).json()
        self.run_id = cap.get("run_id")
        return cap

    def h(self, email):
        return {"Authorization": f"Bearer {self.tokens[email]}", "X-Expected-Run-ID": self.run_id}

    async def login(self, user):
        """Respects the product login rate limit (20/min/IP): reuse a still-valid token (same JWT secret, README §4),
        otherwise log in and, on 429, wait Retry-After (default 61 s) and retry."""
        cached = self.env.token_cache.get(user["email"])
        if cached:
            r = await self.c.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {cached}"})
            if r.status_code == 200:
                self.tokens[user["email"]] = cached
                return
        for _ in range(6):
            r = await self.c.post("/api/v1/auth/login", json={"email": user["email"], "password": user["password"]})
            if r.status_code == 429:
                self.env.rate_limited_waits += 1
                await asyncio.sleep(float(r.headers.get("Retry-After", "61")) + 1)
                continue
            r.raise_for_status()
            self.tokens[user["email"]] = self.env.token_cache[user["email"]] = r.json()["access_token"]
            return
        raise RuntimeError("login kept rate-limited")

    async def call(self, label, method, path, email=None, record=True, **kw):
        headers = kw.pop("headers", {})
        if email:
            headers.update(self.h(email))
        t0 = time.perf_counter()
        r = await self.c.request(method, path, headers=headers, **kw)
        ms = (time.perf_counter() - t0) * 1000
        if record:
            body = None
            try:
                body = r.json()
            except ValueError:
                body = r.text[:300]
            self.trace.append(
                {
                    "label": label,
                    "method": method,
                    "path": path,
                    "request": kw.get("json"),
                    "status": r.status_code,
                    "ms": round(ms, 2),
                    "response": body if len(json.dumps(body, default=str)) < 6000 else "<truncated>",
                }
            )
        return r, ms

    async def now(self, email):
        r, _ = await self.call("clock", "GET", "/api/v1/demo/clock", email, record=False)
        return datetime.fromisoformat(r.json()["station_now"])

    async def vehicle(self, email):
        r, _ = await self.call("vehicles", "GET", "/api/v1/resident/vehicles", email, record=False)
        return r.json()[0]

    async def request_body(self, email, zone, hours, soc_now=30, soc_target=80):
        v = await self.vehicle(email)
        now = await self.now(email)
        return {
            "vehicle_model": v["vehicle_model"],
            "owned_vehicle_id": v.get("vehicle_id") or v.get("owned_vehicle_id"),
            "soc_now": soc_now,
            "soc_target": soc_target,
            "deadline": (now + timedelta(hours=hours)).isoformat(),
            "mode": "walk_in",
            "zone": zone,
        }


def residents(env, start, n):
    return [u for u in env.users if u["role"] == "resident"][start : start + n]


async def book(api, user, zone, hours, label):
    body = await api.request_body(user["email"], zone, hours)
    rq, q_ms = await api.call(f"{label}_quote", "POST", "/api/v1/resident/quotes", user["email"], json=body)
    rc, c_ms = await api.call(
        f"{label}_confirm",
        "POST",
        "/api/v1/resident/bookings",
        user["email"],
        json=body,
        headers={"Idempotency-Key": secrets.token_hex(8)},
    )
    # read_ms is the HTTP round trip measured inside call(); it excludes trace JSON parsing/recording.
    cur, read_ms = await api.call(f"{label}_current", "GET", "/api/v1/resident/bookings/current", user["email"])
    code = None
    if rc.status_code != 201:
        try:
            code = rc.json().get("code")
        except ValueError:
            code = rc.text[:80]
    return {
        "quote_status": rq.status_code,
        "confirm_status": rc.status_code,
        "confirm_code": code,
        "quote_ms": q_ms,
        "confirm_ms": c_ms,
        "e2e_ms": q_ms + c_ms + read_ms,
        "booking_id": rc.json().get("booking_id") if rc.status_code == 201 else None,
        "visible": bool(cur.status_code == 200 and cur.json()),
    }


def db_consistency(env: Env, api: Api, op_email):
    import psycopg

    out = {}
    with psycopg.connect(env.libpq) as con:
        cur = con.cursor()
        cur.execute("select status, count(*) from runs group by status order by status")
        out["runs_by_status"] = dict(cur.fetchall())
        cur.execute("select count(*) from runs where status='active'")
        out["active_runs"] = cur.fetchone()[0]
        # PR-F1: the run that ended right before the current one (B12 checks IT, not the whole DB history)
        cur.execute(
            "select status, finish_reason from runs where status <> 'active' and finished_at is not null "
            "order by finished_at desc limit 1"
        )
        row = cur.fetchone()
        out["previous_run"] = {"status": row[0], "finish_reason": row[1]} if row else None
        # Contract SRC-1.0 §5: consistency is evaluated PER RUN (bookings are RunOwned, column run_id).
        cur.execute(
            "select run_id, resident_id from bookings where status in ('confirmed','queued','charging') "
            "group by run_id, resident_id having count(*) > 1"
        )
        out["residents_with_multiple_active_bookings_same_run"] = len(cur.fetchall())
        cur.execute(
            "select run_id, connector_id from bookings where status='charging' and connector_id is not null "
            "group by run_id, connector_id having count(*) > 1"
        )
        out["connectors_with_multiple_charging_rows_same_run"] = len(cur.fetchall())
        cur.execute("select count(*) from decision_log d left join runs r on r.run_id=d.run_id where r.run_id is null")
        out["decision_log_rows_without_known_run"] = cur.fetchone()[0]
    return out


async def station_consistency(api: Api, op):
    r, _ = await api.call("operator_station", "GET", "/api/v1/operator/station", op, record=False)
    st = r.json()
    conns = st.get("connectors") or st.get("state", {}).get("connectors") or []
    ids = [c.get("booking_id") for c in conns if c.get("booking_id")]
    rb, _ = await api.call("operator_bookings", "GET", "/api/v1/operator/bookings", op, record=False)
    bookings = rb.json() if rb.status_code == 200 else []
    active = [b for b in bookings if b.get("status") in ("confirmed", "queued", "charging")]
    per_res = {}
    for b in active:
        per_res[b["resident_id"]] = per_res.get(b["resident_id"], 0) + 1
    return {
        "connectors_double_booked": len(ids) - len(set(ids)),
        "residents_with_multiple_active": sum(1 for v in per_res.values() if v > 1),
        "api_active_bookings": len(active),
        "api_bookings_total": len(bookings),
    }


async def poll_station(api, op, stop, samples):
    while not stop.is_set():
        _, ms = await api.call("poll_station", "GET", "/api/v1/operator/station", op, record=False)
        samples.append(ms)
        await asyncio.sleep(0.2)


async def phase_sequential(env, res):
    be = Backend(env, f"{env.a.label}_p1_sequential")
    ready_ms = await be.start()
    api = Api(env)
    cap = await api.capability()
    op = env.users[0]
    await api.login(op)
    users = residents(env, 0, 22)
    for u in users:
        await api.login(u)
    rows = []
    for i, u in enumerate(users):
        rows.append(
            {**await book(api, u, "AC" if i % 2 == 0 else "DC", 8 if i % 2 == 0 else 3, "seq"), "warmup": i < 2}
        )
    meas = [r for r in rows if not r["warmup"]]
    res["T2_sequential"] = {
        "run_id": cap.get("run_id"),
        "ready_ms_cold_start": ready_ms,
        "quote_ms": summ([r["quote_ms"] for r in meas if r["quote_status"] == 200]),
        "confirm_ms": summ([r["confirm_ms"] for r in meas if r["confirm_status"] == 201]),
        "e2e_booking_ms": summ([r["e2e_ms"] for r in meas if r["confirm_status"] == 201]),
        "confirm_status_counts": count([r["confirm_status"] for r in meas]),
        "confirm_codes": count([r["confirm_code"] for r in meas if r["confirm_code"]]),
        "visible_after_confirm": sum(1 for r in meas if r["visible"]),
        "station_consistency": await station_consistency(api, op["email"]),
        "resources": be.resources(),
        "rows": rows,
    }
    res["T2_db_consistency_after_sequential"] = db_consistency(env, api, op["email"])
    res["_trace_sequential"] = api.trace
    await api.c.aclose()
    return be


async def phase_concurrent(env, res, k, start, prev):
    prev.stop(graceful=True)
    be = Backend(env, f"{env.a.label}_concurrent{k}")
    ready_ms = await be.start()
    api = Api(env)
    cap = await api.capability()
    op = env.users[0]
    await api.login(op)
    users = residents(env, start, k)
    for u in users:
        await api.login(u)
    bodies = [
        await api.request_body(u["email"], "AC" if i % 3 else "DC", 8 if i % 3 else 3) for i, u in enumerate(users)
    ]
    stop, samples = asyncio.Event(), []
    poller = asyncio.create_task(poll_station(api, op["email"], stop, samples))

    async def one(u, body):
        rq, q_ms = await api.call("conc_quote", "POST", "/api/v1/resident/quotes", u["email"], json=body)
        rc, c_ms = await api.call(
            "conc_confirm",
            "POST",
            "/api/v1/resident/bookings",
            u["email"],
            json=body,
            headers={"Idempotency-Key": secrets.token_hex(8)},
        )
        code = (
            None
            if rc.status_code == 201
            else (
                rc.json().get("code")
                if rc.headers.get("content-type", "").startswith("application/json")
                else rc.text[:80]
            )
        )
        return {
            "quote_status": rq.status_code,
            "confirm_status": rc.status_code,
            "code": code,
            "quote_ms": q_ms,
            "confirm_ms": c_ms,
        }

    t0 = time.perf_counter()
    rows = await asyncio.gather(*(one(u, b) for u, b in zip(users, bodies)))
    wall = time.perf_counter() - t0
    stop.set()
    await poller
    stale = sum(1 for r in rows if r["code"] in ("proposal_expired", "booking_conflict"))
    res[f"T2_concurrent_{k}"] = {
        "run_id": cap.get("run_id"),
        "ready_ms_restart": ready_ms,
        "wall_s": wall,
        "success_rate": sum(1 for r in rows if r["confirm_status"] == 201) / k,
        "stale_quote_rate": stale / k,
        "confirm_status_counts": count([r["confirm_status"] for r in rows]),
        "codes": count([r["code"] for r in rows if r["code"]]),
        "quote_ms": summ([r["quote_ms"] for r in rows]),
        "confirm_ms": summ([r["confirm_ms"] for r in rows]),
        "station_poll_ms": summ(samples),
        "station_consistency": await station_consistency(api, op["email"]),
        "resources": be.resources(),
    }
    res[f"T2_db_consistency_after_concurrent_{k}"] = db_consistency(env, api, op["email"])
    res[f"_trace_concurrent_{k}"] = api.trace
    await api.c.aclose()
    return be


def count(values):
    out = {}
    for v in values:
        out[str(v)] = out.get(str(v), 0) + 1
    return out


async def phase_business(env, res, prev):
    prev.stop(graceful=True)
    be = Backend(env, f"{env.a.label}_business")
    ready_ms = await be.start()
    api = Api(env)
    await api.capability()
    op = env.users[0]
    await api.login(op)
    users = residents(env, 54, 6)
    for u in users:
        await api.login(u)
    biz = {}
    # B12 restart recovery (state after this restart)
    with_old = db_consistency(env, api, op["email"])
    u_prev = residents(env, 2, 1)[0]
    await api.login(u_prev)
    cur, _ = await api.call("B12_current_after_restart", "GET", "/api/v1/resident/bookings/current", u_prev["email"])
    veh, _ = await api.call("B12_vehicles_after_restart", "GET", "/api/v1/resident/vehicles", u_prev["email"])
    b12_ok = (
        with_old["active_runs"] == 1
        and veh.status_code == 200
        and bool(veh.json())
        # PR-F1 (amendment 8): the run right before this restart ended cleanly (stopped), never resumed
        and (with_old.get("previous_run") or {}).get("status") == "stopped"
        and not (cur.status_code == 200 and cur.json())  # by G7 design no booking of the previous run is replayed
    )
    biz["B12_restart_recovery"] = {
        "result": "SUPPORTED_PASS" if b12_ok else "SUPPORTED_FAIL",
        "assertions": "1 active run, the previous run stopped, account+vehicle persist, no replay",
        "previous_run": with_old.get("previous_run"),
        "ready_ms": ready_ms,
        "runs_by_status": with_old["runs_by_status"],
        "account_and_vehicle_persist": bool(veh.status_code == 200 and veh.json()),
        "previous_run_booking_visible_in_new_run": bool(cur.status_code == 200 and cur.json()),
        "note": "By G7 design, operational data of a previous run is not replayed into a new run.",
    }
    # B01 resident booking
    u0 = users[0]
    b01 = await book(api, u0, "AC", 8, "B01")
    expl, _ = await api.call("B01_explanation", "GET", "/api/v1/resident/explanation", u0["email"])
    plan, _ = await api.call("B01_session", "GET", "/api/v1/resident/session", u0["email"])
    biz["B01_resident_booking"] = {
        "result": "SUPPORTED_PASS" if b01["confirm_status"] == 201 and b01["visible"] else "SUPPORTED_FAIL",
        **{k: b01[k] for k in ("quote_status", "confirm_status", "confirm_code")},
        "explanation_status": expl.status_code,
        "session_status": plan.status_code,
    }
    bid = b01["booking_id"]
    # B06 deadline change / B07 SOC change
    if bid:
        now = await api.now(u0["email"])
        r6, _ = await api.call(
            "B06_change_deadline",
            "PATCH",
            f"/api/v1/resident/bookings/{bid}",
            u0["email"],
            json={"deadline": (now + timedelta(hours=10)).isoformat()},
        )
        biz["B06_deadline_change"] = {
            "result": "SUPPORTED_PASS" if r6.status_code == 200 else "SUPPORTED_FAIL",
            "status": r6.status_code,
        }
        r7, _ = await api.call(
            "B07_change_soc", "PATCH", f"/api/v1/resident/bookings/{bid}", u0["email"], json={"soc_target": 70}
        )
        biz["B07_soc_target_change"] = {
            "result": "SUPPORTED_PASS" if r7.status_code == 200 else "SUPPORTED_FAIL",
            "status": r7.status_code,
        }
    # B03 connector contention (AC: 3 ports) + B04 power contention (DC)
    ac = [await book(api, u, "AC", 6, "B03") for u in users[1:4]]
    q, _ = await api.call("B03_queue", "GET", "/api/v1/resident/queue", users[3]["email"])
    sc = await station_consistency(api, op["email"])
    biz["B03_connector_contention"] = {
        "result": "SUPPORTED_PASS" if sc["connectors_double_booked"] == 0 else "SUPPORTED_FAIL",
        "confirm_status": [r["confirm_status"] for r in ac],
        "queue_status": q.status_code,
        "queue": q.json() if q.status_code == 200 else None,
        "station_consistency": sc,
    }
    dc = [await book(api, u, "DC", 2, "B04") for u in users[4:6]]
    # PR-F1 (QA-F1-07): the AC booking's change outcome is always kept next to the scored (DC) result, so an A/B
    # difference on the AC attempt is visible instead of being overwritten.
    ac_attempt = {k: (biz.get(k) or {}).get("status") for k in ("B06_deadline_change", "B07_soc_target_change")}
    if (
        biz.get("B06_deadline_change", {}).get("status") == 409
        or biz.get("B07_soc_target_change", {}).get("status") == 409
    ):
        biz["B06_B07_ac_attempt_observation"] = {
            k: biz.pop(k) for k in ("B06_deadline_change", "B07_soc_target_change") if k in biz
        }
        biz["B06_B07_ac_attempt_observation"]["note"] = (
            "AC queue saturated: change correctly rejected 409 proposal_expired"
        )
    dcb = next(((u, r["booking_id"]) for u, r in zip(users[4:6], dc) if r.get("booking_id")), None)
    if dcb:
        u, b = dcb
        now = await api.now(u["email"])
        r6, _ = await api.call(
            "B06_change_deadline_dc",
            "PATCH",
            f"/api/v1/resident/bookings/{b}",
            u["email"],
            json={"deadline": (now + timedelta(hours=4)).isoformat()},
        )
        biz["B06_deadline_change"] = {
            "result": "SUPPORTED_PASS" if r6.status_code == 200 else "SUPPORTED_FAIL",
            "status": r6.status_code,
            "booking": "DC",
            "change": "deadline +4h from now",
            "ac_attempt_status": ac_attempt.get("B06_deadline_change"),
        }
        r7, _ = await api.call(
            "B07_change_soc_dc", "PATCH", f"/api/v1/resident/bookings/{b}", u["email"], json={"soc_target": 60}
        )
        biz["B07_soc_target_change"] = {
            "result": "SUPPORTED_PASS" if r7.status_code == 200 else "SUPPORTED_FAIL",
            "status": r7.status_code,
            "booking": "DC",
            "change": "soc_target 80 -> 60",
            "ac_attempt_status": ac_attempt.get("B07_soc_target_change"),
        }
    st, _ = await api.call("B04_station", "GET", "/api/v1/operator/station", op["email"])
    stj = st.json() if st.status_code == 200 else {}
    state = stj.get("state") or {}
    total = sum(float(c.get("power_kw") or 0.0) for c in state.get("connectors") or [])
    limit = state.get("available_power_kw")
    grid, grid_limit = stj.get("grid_input_kw"), stj.get("grid_input_limit_kw")
    sc4 = await station_consistency(api, op["email"])
    connectors = state.get("connectors") or []
    ports_ok = all(float(c.get("power_kw") or 0.0) <= float(c.get("max_power_kw") or 0.0) + 1e-6 for c in connectors)
    zones = stj.get("zones") or []
    zones_ok = all(
        float(z.get("output_kw") or 0.0)
        <= min(v for v in (z.get("budget_kw"), z.get("physical_cap_kw")) if v is not None) + 1e-6
        for z in zones
        if z.get("budget_kw") is not None or z.get("physical_cap_kw") is not None
    )
    b04_ok = (  # PR-F1 (amendment 8, QA-F1-03/08): behaviour, not only HTTP 200; missing data fails
        st.status_code == 200
        and bool(connectors)
        and bool(zones)  # QA-F1-10: no vacuous zone check
        and limit is not None
        and total <= float(limit) + 1e-6
        and ports_ok
        and zones_ok
        and (grid_limit is None or (grid is not None and float(grid) <= float(grid_limit) + 1e-6))
        and sc4["connectors_double_booked"] == 0
        and any(r["confirm_status"] in (201, 409) for r in dc)
    )
    biz["B04_power_contention"] = {
        "result": "SUPPORTED_PASS" if b04_ok else "SUPPORTED_FAIL",
        "assertions": "Σ port power <= available limit; each port <= its max; each zone <= min(budget, cap); "
        "grid input <= grid limit; no connector double-booked",
        "zones": zones,
        "available_power_kw": limit,
        "grid_input_kw": grid,
        "grid_input_limit_kw": grid_limit,
        "station_consistency": sc4,
        "confirm_status": [r["confirm_status"] for r in dc],
        "station_snapshot_keys": sorted(stj.keys())[:30],
        "total_power_kw": total,
    }
    # B05 late arrival / B11 reservation lifecycle (check-in, no-show, expiry): probe endpoints
    probes = {}
    for path in ("/api/v1/resident/ardm/quotes", "/api/v1/resident/check-in", "/api/v1/resident/bookings/x/check-in"):
        r, _ = await api.call("probe", "POST", path, u0["email"], json={})
        probes[path] = r.status_code
    biz["B05_late_arrival"] = {
        "result": "NOT_SUPPORTED" if all(v in (404, 405) for v in probes.values()) else "NOT_RUN",
        "probes": probes,
        "note": "No check-in / late-arrival / no-show API in this build",
    }
    if len(ac) > 0 and ac[0].get("booking_id"):
        rc, _ = await api.call(
            "B11_cancel", "DELETE", f"/api/v1/resident/bookings/{ac[0]['booking_id']}", users[1]["email"]
        )
        cancel = rc.status_code
    else:
        cancel = None
    biz["B11_reservation_lifecycle"] = {
        "result": "NOT_SUPPORTED" if all(v in (404, 405) for v in probes.values()) else "NOT_RUN",
        "cancel_status": cancel,
        "note": "Cancel supported; check-in/no-show/expiry lifecycle absent",
    }
    # B09 operator intervention
    s0, _ = await api.call("B09_station_before", "GET", "/api/v1/operator/station", op["email"])
    p0, _ = await api.call("B09_plan_before", "GET", "/api/v1/operator/schedule", op["email"])
    l0, _ = await api.call("B09_log_before", "GET", "/api/v1/operator/decision-log?limit=1", op["email"])
    v0 = (p0.json() if p0.status_code == 200 else {}).get("version")
    seq0 = max(
        (e.get("seq") or 0 for e in ((l0.json() if l0.status_code == 200 else {}).get("items") or [])), default=0
    )
    r1, _ = await api.call("B09_replan", "POST", "/api/v1/operator/schedule/replans", op["email"])
    r2, _ = await api.call("B09_approvals", "GET", "/api/v1/operator/approvals", op["email"])
    r3, _ = await api.call("B09_decision_log", "GET", "/api/v1/operator/decision-log?limit=20", op["email"])
    plan_version = (r1.json() if r1.status_code == 200 else {}).get("version")
    log_items = (r3.json() if r3.status_code == 200 else {}).get("items") or []
    seq1 = max((e.get("seq") or 0 for e in log_items), default=0)
    b09_ok = (  # PR-F1 (amendment 8, QA-F1-01/08): a NEWER plan than the current one, and a new decision-log entry
        (p0.status_code, r1.status_code, r2.status_code, r3.status_code) == (200, 200, 200, 200)
        and isinstance(v0, int)
        and isinstance(plan_version, int)
        and plan_version > v0
        and isinstance(r2.json(), list)
    )  # decision-log growth is recorded, not required: a replan whose setpoints are unchanged sends no command (SAFE-1)
    biz["B09_operator_intervention"] = {
        "result": "SUPPORTED_PASS" if b09_ok else "SUPPORTED_FAIL",
        "assertions": "replan plan version > current plan version; approvals list (decision-log growth recorded only)",
        "plan_version_before": v0,
        "decision_log_seq_before": seq0,
        "decision_log_seq_after": seq1,
        "plan_version_after": plan_version,
        "replan": r1.status_code,
        "approvals": r2.status_code,
        "decision_log": r3.status_code,
    }
    # B08 consent / AI-1 negotiation
    neg, _ = await api.call("B08_negotiations", "GET", "/api/v1/resident/negotiations", u0["email"])
    apr, _ = await api.call("B08_resident_approvals", "GET", "/api/v1/resident/approvals", u0["email"])
    biz["B08_consent_ai1"] = {
        # PR-F1 (QA-F1-02): a proposal merely present is "observed, not exercised" — never a PASS without accept/reject
        "result": "NOT_RUN",
        "observed_negotiations": bool(neg.status_code == 200 and neg.json()),
        "negotiations_status": neg.status_code,
        "negotiations": neg.json() if neg.status_code == 200 else None,
        "approvals_status": apr.status_code,
        "note": "No negotiation proposal arose naturally in this scripted window; accept/reject not exercised",
    }
    # B13 AI-4 WHY
    if bid:
        why, _ = await api.call(
            "B13_why",
            "POST",
            "/api/v1/copilot/why",
            u0["email"],
            json={
                "subject_scope": "own_booking",
                "topic": "assignment",
                "booking_id": bid,
                "at": (await api.now(u0["email"])).isoformat(),
            },
        )
        wj = why.json() if why.status_code == 200 else {}
        # PR-F1 (amendment 8): "assignment" is not a supported WHY topic (backend answers `unsupported`) — kept as a
        # recorded probe only; the scored question uses a supported topic and checks the answer's content.
        live_policy = ((s0.json() if s0.status_code == 200 else {}).get("interactive_scenario") or {}).get("policy_id")
        why_p, _ = await api.call(
            "B13_why_policy",
            "POST",
            "/api/v1/copilot/why",
            u0["email"],
            json={
                "subject_scope": "own_booking",
                "topic": "policy",
                "booking_id": bid,
                "at": (await api.now(u0["email"])).isoformat(),
            },
        )
        res_p = (why_p.json() if why_p.status_code == 200 else {}).get("result") or {}
        reasons = res_p.get("reasons") or []
        codes = sorted({r.get("code") for r in reasons})
        b13_ok = (
            why_p.status_code == 200
            and res_p.get("status") in ("ok", "partial")
            and bool(reasons)
            and all(r.get("fact_refs") and r.get("evidence_refs") for r in reasons)
            and "UNKNOWN_POLICY_REASON_CODE" not in codes
            and live_policy is not None
            and res_p.get("policy_id") == live_policy
        )
        biz["B13_ai_explanation"] = {
            "result": "SUPPORTED_PASS" if b13_ok else "SUPPORTED_FAIL",
            "assertions": "supported topic; status ok|partial; reasons grounded; live policy named; no unknown code",
            "llm_mode": env.environ().get("LLM_PROVIDER"),
            "status": why_p.status_code,
            "why_status": res_p.get("status"),
            "policy_id": res_p.get("policy_id"),
            "live_policy": live_policy,
            "reason_codes": codes,
            "unsupported_topic_probe": {
                "topic": "assignment",
                "http": why.status_code,
                "why_status": (wj.get("result") or {}).get("status"),
            },
        }
    # B10 fault handling — Live has no manual incident injection; exercised through Battle power-drop scenario
    rb, ms = await api.call(
        "B10_battle_power_drop",
        "POST",
        "/api/v1/demo/battle",
        op["email"],
        json={"scenario_id": "hybrid_power_drop", "left_policy_id": "B0", "right_policy_id": "M3a"},
    )
    bj = rb.json() if rb.status_code == 200 else {}
    # PR-F1: the battle response is camelCase (DemoTraceResponse.finalKpis); the previous `kpis` lookup was always empty
    sides = {side: ((bj.get(side) or {}).get("finalKpis") or {}) for side in ("left", "right")}
    incident_events = {
        side: [e for e in ((bj.get(side) or {}).get("keyEvents") or []) if e.get("kind") == "incident"]
        for side in ("left", "right")
    }
    b10_ok = (  # PR-F1 (amendment 8, QA-F1-04): the incidents happened in BOTH runs and both stayed within the limit
        rb.status_code == 200
        and bool(bj.get("incidents"))
        and all(incident_events.values())
        and all(k.get("powerLimitViolations") == 0 for k in sides.values())
        and all((k.get("deliveredEnergyKwh") or 0) > 0 for k in sides.values())
    )
    biz["B10_fault_handling"] = {
        "result": "SUPPORTED_PASS" if b10_ok else "SUPPORTED_FAIL",
        "assertions": "incident key events in both runs; power_limit_violations 0 and energy delivered on both sides",
        "incident_events": {side: len(v) for side, v in incident_events.items()},
        "path": "Battle (isolated)",
        "status": rb.status_code,
        "battle_wall_ms": ms,
        "incidents": bj.get("incidents"),
        "kpis": sides,
    }
    biz["B02_concurrent_booking"] = {"result": "see T2_concurrent_8 / T2_concurrent_24"}
    res["T3_business"] = biz
    # PR-F1 (QA-F1-05): no scored T3 result depends on an LLM (B13 WHY and B01 explanation are deterministic; B08 is
    # NOT_RUN); llm_mode records the provider configured for the backend anyway.
    res["llm_dependent_scored_results"] = []
    res["T3_resources"] = be.resources()
    res["_trace_business"] = api.trace
    await api.c.aclose()
    be.stop(graceful=True)


async def main_async(a):
    env = Env(a)
    out = Path(a.out_dir)
    out.mkdir(parents=True, exist_ok=True)
    res = {
        "label": a.label,
        "root": a.root,
        "started": datetime.now().isoformat(timespec="seconds"),
        "time_scale": a.time_scale,
        "contract": "SRC-1.0",
        # PR-F1 (amendment 8): LLM-dependent results are labelled with the provider actually configured (mock / live)
        "llm_mode": env.environ().get("LLM_PROVIDER"),
        # PR-F1 (QA-F1-06): what exactly was measured — product root and harness, commit + dirty state
        "provenance": {"root": _git_state(a.root), "harness": _git_state(Path(__file__).parent)},
        "method": "Client-side time.perf_counter around each single HTTP request (httpx, loopback). Booking latency = "
        "quote request, confirm request, and e2e = quote + confirm + one GET current booking. All logins (and any "
        "wait caused by the product login rate limit 20/min/IP, counted in login_rate_limit_waits) happen BEFORE "
        "the timed section and are never included in booking latency. Concurrent phases: all K residents logged in "
        "and request bodies prepared first; only quote+confirm run under asyncio.gather. Each phase starts after a "
        "backend restart (new run). Resources: launcher + child interpreter via Get-Process at phase end.",
    }
    if a.provision:
        log = []
        provision(env, log)
        res["provision"] = log
    started = []
    orig_start = Backend.start

    async def tracked_start(self):
        started.append(self)
        return await orig_start(self)

    Backend.start = tracked_start
    try:
        be = await phase_sequential(env, res)
        be = await phase_concurrent(env, res, 8, 22, be)
        be = await phase_concurrent(env, res, 24, 30, be)
        await phase_business(env, res, be)
    finally:
        for b in started:
            b.stop(graceful=True)
    res["login_rate_limit_waits"] = env.rate_limited_waits
    res["finished"] = datetime.now().isoformat(timespec="seconds")
    traces = {k: res.pop(k) for k in [k for k in res if k.startswith("_trace")]}
    (out / f"T2_T3_{a.label}.json").write_text(
        json.dumps(res, ensure_ascii=False, indent=1, default=str), encoding="utf-8"
    )
    (out / f"T2_T3_{a.label}_api_trace.json").write_text(
        json.dumps(traces, ensure_ascii=False, indent=1, default=str), encoding="utf-8"
    )
    print(json.dumps({k: v for k, v in res.items() if not k.startswith("T2_sequential")}, default=str)[:3000])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", default=str(Path(__file__).resolve().parents[2]))
    for k in ("--env-dir", "--pg-port", "--db", "--api-port", "--label", "--out-dir"):
        ap.add_argument(k, required=True)
    ap.add_argument("--fe-port", default="3000")
    ap.add_argument("--time-scale", default="60")
    ap.add_argument("--provision", action="store_true")
    asyncio.run(main_async(ap.parse_args()))


if __name__ == "__main__":
    main()
