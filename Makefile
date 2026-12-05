.PHONY: install demo-launcher run test eval-test lint format format-check docs-check docs-check-product openapi openapi-check migrate eval eval-strict eval-agent eval-agent-canonical \
	benchmark check-fast check check-all web-check typecheck clean

# Windows không có `python3`; trong venv / CI lệnh `python` luôn có. Ghi đè: make test PYTHON=python3
PYTHON ?= python
export PYTHONIOENCODING := utf-8

# Cài môi trường dev/CI từ manifest thống nhất requirements.txt qua scripts/dependencies.py
# (ev2gym cài --no-deps ở bước riêng). Cùng phiên bản với Dockerfile và .github/workflows/ci.yml.
EV2GYM_VERSION := 2.0.0

install:
	$(PYTHON) scripts/dependencies.py install backend

demo-launcher:
	@bash scripts/demo_launcher.sh

# Local PostgreSQL checkpoint; see README §4 for explicit migration, catalog and account seeding.
run:
	$(PYTHON) -m uvicorn src.main:app --host 127.0.0.1 --port 8000 --workers 1 --no-proxy-headers

test:
	$(PYTHON) -m pytest tests/ -v

# Separate eval fixtures require the explicit disposable PostgreSQL test URL too.
eval-test:
	APP_ENV=test OPENAI_API_KEY="" OPENAI_BASE_URL="" LLM_PROVIDER=openai \
	LANGCHAIN_TRACING_V2=false AGENT_DEMO_SERVICES=false DATABASE_URL="" \
	$(PYTHON) -m pytest eval/tests/ -q --tb=short -p no:cacheprovider

lint:
	ruff check src/ tests/

format:
	ruff format src/ tests/

format-check:
	ruff format --check src/ tests/

docs-check:
	$(PYTHON) scripts/check_docs.py

# Cổng kiểm docs sản phẩm F06 (guidebook + product allowlist / anchors / repo paths).
docs-check-product:
	$(PYTHON) scripts/check_docs.py --all

# Hợp đồng API cho web (ADR-009): ghi lại frontend/openapi.json sau khi đổi model/endpoint,
# rồi chạy `npm run gen:api` trong frontend/.
openapi:
	$(PYTHON) scripts/export_openapi.py

openapi-check:
	$(PYTHON) scripts/export_openapi.py --check

# Áp migration schema (ADR-005). DB lấy từ DATABASE_URL / .env.
migrate:
	alembic upgrade head

# Eval regression của template — chạy agent qua golden dataset, judge tách generator.
# Mặc định ghi eval/results/report.md (file được track). Chạy thử: thêm `--out <đường dẫn tạm>`.
# Không cần API key (offline stub mode); có key là chạy LLM thật.
eval:
	$(PYTHON) eval/run_eval.py

eval-strict:
	$(PYTHON) eval/run_eval.py --strict

# Kiểm dataset F1 lịch sử và ngưỡng bằng catalog fixture. Không gọi LLM.
eval-agent:
	$(PYTHON) eval/run_agent_eval.py --legacy-fixture --offline

eval-agent-canonical:
	$(PYTHON) eval/run_agent_eval.py --canonical-fixture --offline

# Benchmark B0 / M2b / M3a / M3b (AC7) — cùng kịch bản config/scenarios/, cùng biểu giá, trên HybridStation.
# Xuất eval/results/benchmark.{md,json} (kind generated; S8 đọc baseline có version trong eval/evidence/*-baseline/).
benchmark:
	$(PYTHON) eval/run_benchmark.py

typecheck:
	mypy src/

# Static + DB-free smoke tooling/config; no product DB. Run from a clean test snapshot.
CHECK_FAST_TOOLING := scripts/verify_g75b.py scripts/tests eval/run_benchmark.py scripts/check_docs.py \
	scripts/demo_launcher.py scripts/launcher scripts/smoke_launcher.py scripts/seed_catalog.py
check-fast: lint format-check docs-check-product openapi-check
	$(PYTHON) -m pytest scripts/tests -q --tb=short
	$(PYTHON) -m ruff check $(CHECK_FAST_TOOLING)
	$(PYTHON) -m ruff format --check $(CHECK_FAST_TOOLING)
	node --check scripts/launcher/launcher.js
	node --check scripts/smoke_launcher.mjs
	bash -n scripts/demo_launcher.sh

# Bộ check bắt buộc sau mỗi thay đổi code (không sửa file): lint + format + test + docs.
check: lint format-check test docs-check

# Như `check`, thêm các bước CI sẽ chạy: hợp đồng OpenAPI và eval offline.
check-all: check openapi-check eval-agent

# Bốn bước CI của web.
web-check:
	cd frontend && npm run lint && npm run typecheck && npm test && npm run build

clean:
	find . -type d -name __pycache__ -exec rm -rf {} +
	find . -type d -name .pytest_cache -exec rm -rf {} +
	find . -type d -name .ruff_cache -exec rm -rf {} +
