#!/usr/bin/env bash
# Internal driver launched by verify_g75b.py using independent snapshots.
set -Eeuo pipefail
MODE=${1:?}
OUT=${G75B_OUT:?}
TREE=${G75B_SOURCE:?}
RUN_TREE=${G75B_BEHAVIOR:?}
project=''
finished=0
exec > >(tee "$OUT/terminal.log") 2>&1
cleanup() {
  rc=$?
  trap - EXIT ERR
  set +e
  if [[ -n "$project" && -f "$OUT/owner" ]]; then
    (cd "$RUN_TREE" && bash scripts/ci_postgres.sh stop "$project" "$OUT/owner")
    clean_rc=$?
    if [[ "$clean_rc" != 0 ]]; then echo "Owned Docker cleanup failed"; rc=1; fi
  fi
  if [[ "$rc" == 0 && "$finished" == 1 ]]; then
    if [[ "$MODE" == full-g76 ]]; then echo "=== G7.6 LOCAL MATRIX PASS — evidence sealing and review pending ==="
    elif [[ "$MODE" == full ]]; then echo "=== G7.5B v2 LOCAL VERIFICATION PASS ==="
    else echo "=== PREFLIGHT ONLY PASS — runtime NOT_RUN ==="; fi
  else
    [[ "$rc" != 0 ]] || rc=1
    echo "=== Candidate VERIFICATION FAILED (exit=$rc) ==="
  fi
  echo "Logs and snapshots retained: $OUT"
  exit "$rc"
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
trap 'echo "Failure at line $LINENO, exit=$?" >&2' ERR
cd "$TREE"
"$PYTHON_BIN" --version
"$PYTHON_BIN" scripts/dependencies.py check backend
backend() {
  { printf 'backend'; printf ' %q' "$@"; printf '
'; } >> "$OUT/commands.log"
  env -i PATH="$PATH" HOME="$HOME" APP_ENV=test TEST_DATABASE_URL="${TEST_DATABASE_URL:-}" \
    OPENAI_API_KEY= OPENAI_BASE_URL= GOOGLE_API_KEY= LLM_PROVIDER=openai \
    LANGCHAIN_TRACING_V2=false LANGSMITH_TRACING=false AGENT_DEMO_SERVICES=false GIT_OPTIONAL_LOCKS=0 \
    OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 "$PYTHON_BIN" "$@"
}
echo "=== Static / docs / source integrity ==="
tooling=(scripts/check_docs.py scripts/dependencies.py scripts/export_openapi.py scripts/pg_test_schema.py scripts/seed_catalog.py scripts/seed_demo_accounts.py scripts/checkpoint_test_env.py scripts/smoke_docker_checkpoint.py scripts/measure_showcase.py scripts/verify_g75b.py scripts/browser_g76.py scripts/compare_pre_g7.py scripts/g76_evidence.py scripts/tests)
backend -m ruff check src tests migrations eval "${tooling[@]}"
backend -m ruff format --check src tests migrations eval "${tooling[@]}"
backend scripts/check_docs.py --all
backend scripts/export_openapi.py --check
bash -n scripts/ci_postgres.sh
bash -n scripts/setup.sh
backend - <<'PYCI'
from pathlib import Path
import yaml
wf=yaml.load(Path(".github/workflows/ci.yml").read_text(),Loader=yaml.BaseLoader)
assert tuple(wf["jobs"])==("backend","simulator","frontend","docker-smoke","deploy")
assert wf["jobs"]["deploy"]["if"]=="github.event_name == 'push' && (github.ref == 'refs/heads/develop' || github.ref == 'refs/heads/main')"
assert wf["jobs"]["deploy"]["needs"]==["backend","simulator","frontend","docker-smoke"]
for path in ("render.yaml","render.test.yaml"):
    d=yaml.load(Path(path).read_text(),Loader=yaml.BaseLoader)
    env={x["key"]:x for x in d["services"][0]["envVars"]}
    assert env["DATABASE_URL"]=={"key":"DATABASE_URL","sync":"false"}
    assert env["APP_ENV"]["value"]=="production"
print("Workflow and Render YAML static checks PASS (not remote CI/deployment).")
PYCI
# Checksums directly from accepted ea27fba. Current G7.4 handoff saved without changing bytes.
backend -m unittest discover -s scripts/tests -p 'test_*.py'
if [[ "$MODE" == --preflight-only ]]; then finished=1; exit 0; fi
cd "$RUN_TREE"
env -i PATH="$PATH" HOME="$HOME" docker --context default version --format 'Docker Engine {{.Server.Version}}'
echo "=== Start isolated Docker PostgreSQL test service ==="
project="cp-g75-local-${OUT##*.}"
project=${project,,}
port=$(bash scripts/ci_postgres.sh start "$project" "$OUT/owner")
export TEST_DATABASE_URL="postgresql+psycopg://chargepilot_test:chargepilot_test_only@127.0.0.1:$port/chargepilot_test"
backend - <<'PYPG'
from scripts.pg_test_schema import base_url
from src.db.session import make_engine
from sqlalchemy import text
engine=make_engine(base_url(), dedicated=True)
try:
    with engine.connect() as conn:
        identity=conn.execute(text("SELECT current_database(), current_user, (SELECT rolsuper OR rolcreatedb OR rolcreaterole FROM pg_roles WHERE rolname=current_user)")).one()
        assert tuple(identity)==("chargepilot_test","chargepilot_test",False)
        print("PG test identity:",tuple(identity),"version:",conn.scalar(text("SHOW server_version")))
finally: engine.dispose()
PYPG
echo "=== Backend full ==="
backend -m pytest tests/ -q --tb=short --durations=40 --durations-min=0.1 --junitxml="$OUT/backend.xml" | tee "$OUT/backend.log"
echo "=== Eval full ==="
backend -m pytest eval/tests/ -q --tb=short -p no:cacheprovider | tee "$OUT/eval.log"
for mode in legacy canonical; do
  backend eval/run_agent_eval.py --"${mode}"-fixture --offline --out "$OUT/f1-$mode-offline"
  backend eval/run_agent_eval.py --"${mode}"-fixture --out "$OUT/f1-$mode-mock"
done
backend eval/run_eval.py --smoke --out "$OUT/template-eval.md"

echo "=== Simulator minimal ==="
if [[ -z "${MINIMAL_PYTHON:-}" ]]; then
  "$PYTHON_BIN" -m venv "$OUT/simulator"
  MINIMAL_PYTHON="$OUT/simulator/bin/python"
  "$MINIMAL_PYTHON" scripts/dependencies.py install simulator
else
  MINIMAL_PYTHON=$(command -v "$MINIMAL_PYTHON")
  MINIMAL_PYTHON=$("$MINIMAL_PYTHON" -c 'import os,sys; print(os.path.abspath(sys.executable))')
fi
"$MINIMAL_PYTHON" scripts/dependencies.py check simulator
env -i PATH="$PATH" HOME="$HOME" OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 "$MINIMAL_PYTHON" -m pytest src/simulator/tests/ -q --tb=short -p no:cacheprovider | tee "$OUT/simulator.log"
echo "=== 16 benchmark regression runs ==="
COMMON=(--g75-station-fixture --station-profile hybrid_9port --scenario-purpose battle --scenarios hybrid_evening,hybrid_power_drop --strategies B0,M3a --seeds 42 --strict-incidents)
backend eval/run_benchmark.py "${COMMON[@]}" --catalog historical --dc-provider synthetic_taper_v1 --tariff historical --out "$OUT/history"
CANDIDATE=(--catalog canonical-seed --dc-provider vinfast_profiles_v0_1)
backend eval/run_benchmark.py "${COMMON[@]}" "${CANDIDATE[@]}" --out "$OUT/canonical-legacy"
backend eval/run_benchmark.py "${COMMON[@]}" "${CANDIDATE[@]}" --tariff weekly-seed --reference-date 2026-11-23 --out "$OUT/weekly-monday"
backend eval/run_benchmark.py "${COMMON[@]}" "${CANDIDATE[@]}" --tariff weekly-seed --reference-date 2026-11-29 --out "$OUT/weekly-sunday"
backend - "$OUT" <<'PYBENCH'
import json,sys
from pathlib import Path
root=Path(sys.argv[1])
def rows(mode):
    return json.loads((root/mode/"benchmark.json").read_text())["runs"]
h,c,m,s=(rows(mode) for mode in ("history","canonical-legacy","weekly-monday","weekly-sunday"))
assert len(h)==len(c)==len(m)==len(s)==4
def kpis(row):
    return {k:v for k,v in row["kpis"].items() if k!="replan_p95_seconds"}
expected_h=[{'on_time_rate': 0.6666666666666666, 'wait_mean_minutes': 233.25, 'wait_p90_minutes': 586.0, 'unmet_energy_kwh': 294.027, 'delivered_energy_kwh': 395.463, 'service_rate': 0.875, 'energy_cost_vnd': 1670258.0, 'peak_load_kw': 214.853, 'power_limit_violations': 0, 'blocked_commands': 0}, {'on_time_rate': 0.6666666666666666, 'wait_mean_minutes': 233.25, 'wait_p90_minutes': 586.0, 'unmet_energy_kwh': 294.21, 'delivered_energy_kwh': 395.279, 'service_rate': 0.875, 'energy_cost_vnd': 1561553.0, 'peak_load_kw': 209.727, 'power_limit_violations': 0, 'blocked_commands': 0}, {'on_time_rate': 0.6666666666666666, 'wait_mean_minutes': 233.62, 'wait_p90_minutes': 586.0, 'unmet_energy_kwh': 305.753, 'delivered_energy_kwh': 383.736, 'service_rate': 0.875, 'energy_cost_vnd': 1617996.0, 'peak_load_kw': 134.461, 'power_limit_violations': 0, 'blocked_commands': 0}, {'on_time_rate': 0.6, 'wait_mean_minutes': 233.62, 'wait_p90_minutes': 586.0, 'unmet_energy_kwh': 294.289, 'delivered_energy_kwh': 395.201, 'service_rate': 0.875, 'energy_cost_vnd': 1561203.0, 'peak_load_kw': 129.884, 'power_limit_violations': 0, 'blocked_commands': 0}]
expected_c=[{'on_time_rate': 0.6666666666666666, 'wait_mean_minutes': 233.25, 'wait_p90_minutes': 586.0, 'unmet_energy_kwh': 298.535, 'delivered_energy_kwh': 390.954, 'service_rate': 0.875, 'energy_cost_vnd': 1645582.0, 'peak_load_kw': 203.564, 'power_limit_violations': 0, 'blocked_commands': 0}, {'on_time_rate': 0.6666666666666666, 'wait_mean_minutes': 233.25, 'wait_p90_minutes': 586.0, 'unmet_energy_kwh': 298.719, 'delivered_energy_kwh': 390.771, 'service_rate': 0.875, 'energy_cost_vnd': 1537221.0, 'peak_load_kw': 198.389, 'power_limit_violations': 0, 'blocked_commands': 0}, {'on_time_rate': 0.6666666666666666, 'wait_mean_minutes': 233.62, 'wait_p90_minutes': 586.0, 'unmet_energy_kwh': 307.427, 'delivered_energy_kwh': 382.062, 'service_rate': 0.875, 'energy_cost_vnd': 1606086.0, 'peak_load_kw': 134.461, 'power_limit_violations': 0, 'blocked_commands': 0}, {'on_time_rate': 0.6666666666666666, 'wait_mean_minutes': 233.62, 'wait_p90_minutes': 586.0, 'unmet_energy_kwh': 298.7, 'delivered_energy_kwh': 390.789, 'service_rate': 0.875, 'energy_cost_vnd': 1537264.0, 'peak_load_kw': 129.83, 'power_limit_violations': 0, 'blocked_commands': 0}]
assert [kpis(r) for r in h]==expected_h, "Historical G7.2 non-timing KPI drift"
assert [kpis(r) for r in c]==expected_c, "Canonical G7.2 non-timing KPI drift"
assert [kpis(r) for r in m]==expected_c, "Monday weekly fixture should match legacy"
for old,can,mon,sun in zip(h,c,m,s,strict=True):
    assert len({(r["scenario_id"],r["policy_id"]) for r in (old,can,mon,sun)})==1
    assert all(v==0 for r in (old,can,mon,sun) for v in r["violations"].values())
    assert old["experiment"]["dc_charging_model"]["name"]=="synthetic_taper_v1"
    for r in (can,mon,sun):
        assert r["experiment"]["dc_charging_model"]["name"]=="vinfast_profiles_v0_1"
        assert r["experiment"]["vehicle_catalog"]["source"]=="canonical-seed"
    assert old["experiment"]["tariff_sha256"]==can["experiment"]["tariff_sha256"]
    assert "tariff_version" not in can["experiment"] or can["experiment"]["tariff_version"] is None
    assert mon["experiment"]["tariff_version"]["reference_date"]=="2026-11-23"
    assert sun["experiment"]["tariff_version"]["reference_date"]=="2026-11-29"
    assert all(r["experiment"]["tariff_version"]["content_hash"]=="923a15126283bb072d42bb2d0534d2abf949f4d18ac597e9d278fb67394709a4" for r in (mon,sun))
    assert old["inputs"]["physical_workload_sha256"]==can["inputs"]["physical_workload_sha256"]==mon["inputs"]["physical_workload_sha256"]
    assert sun["kpis"]["energy_cost_vnd"]<mon["kpis"]["energy_cost_vnd"]
    assert all(sun["kpis"][key]==mon["kpis"][key] for key in ("delivered_energy_kwh","unmet_energy_kwh","on_time_rate"))
    print(mon["scenario_id"],mon["policy_id"],"Monday → Sunday cost:",mon["kpis"]["energy_cost_vnd"],"→",sun["kpis"]["energy_cost_vnd"],"VND; hard violations 0")
print("All 16 benchmark runs PASS")
PYBENCH
echo "=== Product CP-01 baseline at 248.21 kW (12 new runs) ==="
PRODUCT=(--station-profile hybrid_9port --scenario-purpose battle --scenarios hybrid_evening,hybrid_power_drop --strategies B0,M3a --seeds 42 --strict-incidents --catalog canonical-seed --dc-provider vinfast_profiles_v0_1)
backend eval/run_benchmark.py "${PRODUCT[@]}" --out "$OUT/product-legacy"
backend eval/run_benchmark.py "${PRODUCT[@]}" --tariff weekly-seed --reference-date 2026-11-23 --out "$OUT/product-monday"
backend eval/run_benchmark.py "${PRODUCT[@]}" --tariff weekly-seed --reference-date 2026-11-29 --out "$OUT/product-sunday"
backend - "$OUT" <<'PYPRODUCT'
import json, math, sys
from pathlib import Path
import yaml
from src.models.station import StationConfig
from src.services.experiment import canonical_sha256
config=StationConfig.model_validate(yaml.safe_load(Path("config/stations/hybrid_9port.yaml").read_text()),extra="forbid")
config_hash=canonical_sha256(config.model_dump(mode="json"))
def load(mode):
    folder=Path(sys.argv[1])/mode
    manifest=json.loads((folder/"manifest.json").read_text())
    assert manifest["source_profile_id"]=="hybrid_9port"
    assert manifest["station_id"]=="CP-01" and manifest["station_config_sha256"]==config_hash
    return json.loads((folder/"benchmark.json").read_text())["runs"]
a,b,c=(load("product-"+mode) for mode in ("legacy","monday","sunday"))
assert len(a)==len(b)==len(c)==4
keys=("scenario_id","policy_id")
for legacy,mon,sun in zip(a,b,c,strict=True):
    assert all(legacy[k]==mon[k]==sun[k] for k in keys)
    for row in (legacy,mon,sun):
        assert all(v==0 for v in row["violations"].values())
        assert row["experiment"]["dc_charging_model"]["name"]=="vinfast_profiles_v0_1"
        assert row["experiment"]["vehicle_catalog"]["source"]=="canonical-seed"
    assert mon["inputs"]["physical_workload_sha256"]==legacy["inputs"]["physical_workload_sha256"]
    assert {k:v for k,v in legacy["kpis"].items() if k!="replan_p95_seconds"}=={k:v for k,v in mon["kpis"].items() if k!="replan_p95_seconds"}
    for row,reference in ((mon,"2026-11-23"),(sun,"2026-11-29")):
        assert row["experiment"]["tariff_version"]["reference_date"]==reference
        assert row["experiment"]["tariff_version"]["content_hash"]=="923a15126283bb072d42bb2d0534d2abf949f4d18ac597e9d278fb67394709a4"
    assert all(math.isfinite(row["kpis"][k]) and row["kpis"][k]>=0 for row in (legacy,mon,sun) for k in ("delivered_energy_kwh","unmet_energy_kwh","energy_cost_vnd"))
    print(mon["scenario_id"],mon["policy_id"],"observed product cost VND:",mon["kpis"]["energy_cost_vnd"],"→",sun["kpis"]["energy_cost_vnd"])
print("12 current product benchmark runs PASS (new KPI baseline, not a historical equality claim)")
PYPRODUCT

echo "=== PostgreSQL Showcase measurement ==="
reference=G7.5B-v2
if [[ "$MODE" == full-g76 ]]; then
  reference=G7.6
  backend scripts/compare_pre_g7.py --archive "$CP_G76_BASELINE" --out "$OUT/pre-g7" | tee "$OUT/pre-g7.log"
fi
backend scripts/measure_showcase.py --smoke --out "$OUT/measurement-smoke.json" --reference "$reference"
backend scripts/measure_showcase.py --out "$OUT/measurement-full.json" --reference "$reference"
echo "=== Frontend reproducible build ==="
(
  cd frontend
  node --version
  npm --version
  npm ci
  export NEXT_TELEMETRY_DISABLED=1
  before=$(sha256sum src/lib/api/schema.d.ts)
  npm run gen:api
  [[ "$before" == "$(sha256sum src/lib/api/schema.d.ts)" ]]
  npm run lint
  npm run typecheck
  npm test | tee "$OUT/frontend-test.log"
  if [[ "$MODE" == full-g76 ]]; then
    export NEXT_PUBLIC_API_URL="http://127.0.0.1:$CP_G76_API_PORT"
  fi
  npm run build | tee "$OUT/frontend-build.log"
)
if [[ "$MODE" == full-g76 ]]; then
  echo "=== Real Chromium browser on isolated PostgreSQL-backed Uvicorn + Next ==="
  chromium=()
  if [[ -n "${CP_G76_CHROMIUM:-}" ]]; then chromium=(--chromium "$CP_G76_CHROMIUM"); fi
  backend scripts/browser_g76.py --api-port "$CP_G76_API_PORT" --frontend-port "$CP_G76_FRONTEND_PORT" \
    --playwright-dir "$CP_G76_PLAYWRIGHT" "${chromium[@]}" --out "$OUT/browser.json"
fi
echo "=== Real Docker runtime smoke (same image CMD/PG/credentials as CI) ==="
revision=$(backend -c 'from src.services.demo_trace_service import trace_revision; r = trace_revision(); print(r.base_commit, r.working_tree_fingerprint or "")')
read -r commit dirty <<< "$revision"
env -i PATH="$PATH" HOME="$HOME" docker --context default build \
  --build-arg "CP_SOURCE_COMMIT=$commit" --build-arg "CP_SOURCE_DIRTY_FINGERPRINT=$dirty" \
  --label "com.chargepilot.test-owner=$project" -t "p019-backend:$project" .
docker_final=()
if [[ "$MODE" == full-g76 ]]; then docker_final=(--final-output "$OUT/docker-final.json"); fi
backend scripts/smoke_docker_checkpoint.py --project "$project" "${docker_final[@]}" | tee "$OUT/docker-smoke.log"
# Exit trap verifies zero test schemas, stops owned project, removes tagged image and copy.
git diff --check HEAD
finished=1
