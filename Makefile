.PHONY: install run test eval-test lint format format-check docs-check docs-check-product openapi openapi-check migrate eval eval-strict eval-agent \
	benchmark check check-all web-check typecheck clean

# Windows không có `python3`; trong venv / CI lệnh `python` luôn có. Ghi đè: make test PYTHON=python3
PYTHON ?= python
export PYTHONIOENCODING := utf-8

# Cài môi trường dev/CI từ manifest thống nhất requirements.txt qua scripts/dependencies.py
# (ev2gym cài --no-deps ở bước riêng). Cùng phiên bản với Dockerfile và .github/workflows/ci.yml.
EV2GYM_VERSION := 2.0.0

install:
	$(PYTHON) scripts/dependencies.py install backend

# Generic local dev server (reload, bind 0.0.0.0). Cho Interactive Showcase persona cục bộ
# (loopback APP_HOST=127.0.0.1, --workers 1, SQLite run DB riêng), dùng lệnh Quick Start trong README.md.
run:
	uvicorn src.main:app --reload --host 0.0.0.0 --port 8000

test:
	pytest tests/ -v

# Bộ kiểm thử research/eval/tooling tách khỏi product regression (chạy biệt lập, không dùng LLM/DB thật).
eval-test:
	@tmp_dir=$$(mktemp -d); \
	trap 'rm -rf "$$tmp_dir"' EXIT; \
	APP_ENV=test OPENAI_API_KEY="" OPENAI_BASE_URL="" LLM_PROVIDER=openai \
	LANGCHAIN_TRACING_V2=false AGENT_DEMO_SERVICES=false \
	TEST_DATABASE_URL="" DATABASE_URL="sqlite:///$$tmp_dir/eval-test.db" \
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

# Eval Agent F1 trên bộ câu yêu cầu sạc có nhãn (PRD §8). --offline: chỉ kiểm dataset + ngưỡng, không gọi LLM.
eval-agent:
	$(PYTHON) eval/run_agent_eval.py --offline

# Benchmark B0 / M2b / M3a / M3b (AC7) — cùng kịch bản config/scenarios/, cùng biểu giá, trên HybridStation.
# Xuất eval/results/benchmark.{md,json} (kind generated; S8 đọc baseline có version trong eval/evidence/*-baseline/).
benchmark:
	$(PYTHON) eval/run_benchmark.py

typecheck:
	mypy src/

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
