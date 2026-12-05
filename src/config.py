from functools import lru_cache
from os import getenv
from typing import Literal

from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

DEFAULT_DATABASE_URL = ""
DEMO_LOOPBACK_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})


# PR-O4 (f6c109d D-21): opt-in R&D policy packs (services/runtime.enable_policy_packs), never in production.
POLICY_PACK_NAMES = ("operational_v2", "realtime_v3", "bbf")
FROZEN_LIVE_STRATEGIES = (
    "B0",
    "M2b",
    "M3a",
    "M3b",
)  # registry.FROZEN_POLICY_IDS — the only live policies in production
# PR-L1 (D-05): R&D policies allowed as LIVE policy (env B only) — those that passed AB-1/AB-1b (T1) and AB-3 (T2 + T3).
# Battle-only policies (LAB2-BBF, OV2-ACLA, RT3 ablations) are refused. Adding an id here needs its AB-3 evidence.
RND_LIVE_POLICY_IDS = ("RT3-C2", "M3a-RCL")


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # App
    app_name: str = "ChargePilot"
    app_env: Literal["development", "production", "test"] = "development"
    app_port: int = Field(default=8000, ge=1, le=65535)
    app_host: str = "0.0.0.0"
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"
    cors_origins: str = "http://localhost:3000"

    # LLM — cascade router: mỗi task type một model (bài học cost-management:
    # không đốt model mạnh cho việc classify). Judge PHẢI khác model generator
    # để tránh self-preference bias (bài học team 002 — eval judge riêng).
    openai_api_key: str = ""
    google_api_key: str = ""  # tuỳ chọn: key riêng cho Gemini Audio-in nếu OPENAI_API_KEY là key OpenAI (sk-...)
    openai_base_url: str = ""  # tuỳ chọn: đổi endpoint OpenAI-compatible (vd Gemini / OpenRouter) ngay ở chế độ openai
    model_name: str = "gpt-4o"  # legacy alias cho model_generate
    model_classify: str = "gpt-4o-mini"  # cheap: classify / route / quyết định tool
    model_generate: str = "gpt-4o"  # strong: sinh câu trả lời cuối
    model_judge: str = "gpt-4o-mini"  # judge: khác model_generate mặc định
    # 0.2: câu trả lời của ChargePilot là diễn đạt lại dữ kiện do code tính, không cần sáng tạo.
    llm_temperature: float = Field(default=0.2, ge=0.0, le=2.0)
    llm_timeout_seconds: float = Field(default=20.0, gt=0, le=120)  # quá hạn → 503 llm_unavailable → frontend dùng form

    # LLM provider — đổi qua lại bằng 1 dòng .env, không sửa code (src/services/llm.py):
    #   openai = gọi API (OPENAI_API_KEY + MODEL_*)
    #   local  = server OpenAI-compatible tự host (Ollama / vLLM / LM Studio trên VM) — LOCAL_LLM_*
    #   mock   = bộ não luật cố định, KHÔNG gọi mạng (src/llm_chat/mock_llm.py) — dev/test khi chưa có key/VM
    llm_provider: Literal["openai", "local", "mock"] = "openai"
    local_llm_base_url: str = "http://localhost:11434/v1"  # Ollama mặc định; vLLM: http://<vm-ip>:8000/v1
    local_llm_api_key: str = "local"  # Ollama bỏ qua; vLLM chạy với --api-key thì điền đúng key đó
    local_llm_model: str = "qwen2.5:7b-instruct"  # dùng cho cả classify lẫn generate
    local_llm_judge_model: str = ""  # eval judge — PHẢI khác LOCAL_LLM_MODEL; trống = không có judge local
    # Cách ép output theo schema: json_schema hợp với cả Ollama ≥ 0.5 và vLLM mà không cần cờ tool-calling.
    local_llm_structured_method: Literal["json_schema", "function_calling", "json_mode"] = "json_schema"

    # Voice ASR (đa vùng miền Bắc/Trung/Nam — src/services/speech.py):
    #   gemini           = gọi Gemini Audio-in bằng key hiện có (khuyên dùng trên máy RAM ≤ 8 GB không GPU)
    #   local_phowhisper = dự phòng trên VM riêng chạy vinai/PhoWhisper-medium / large (chưa cài cục bộ)
    #   mock             = trả transcript mẫu cho test offline
    asr_provider: Literal["gemini", "local_phowhisper", "mock"] = "gemini"
    asr_fallback_provider: Literal["none", "local_phowhisper", "mock"] = "none"
    asr_model: str = "gemini-3.8-flash"
    asr_fallback_models: str = "gemini-3.8-flash,gemini-3.1-flash-lite"
    asr_timeout_seconds: float = Field(default=25.0, gt=0, le=120)
    local_asr_base_url: str = ""  # URL VM PhoWhisper dự phòng (vd http://<vm-ip>:8001/transcribe)

    # Agent dev tools (CHỈ dev/local — validator bên dưới chặn ở production):
    # AGENT_DEMO_SERVICES: tool sạc dùng dịch vụ giả lập trong bộ nhớ (services/charging_demo.py) tới khi T2.2 xong.
    agent_demo_services: bool = False

    # Agent loop — escape hatch chống loop vô hạn (bài học team 011:
    # luôn phải có một đường tới END dù LLM cứ đòi gọi tool mãi)
    agent_max_iterations: int = Field(default=8, ge=1, le=50)

    # Database
    database_url: str = DEFAULT_DATABASE_URL
    g7_isolated_checkpoint: bool = False

    # Cấu hình hạ tầng cho Showcase. Trạm/kịch bản dùng YAML, xe/giá ghim qua PostgreSQL.
    # FR1 / T1.7 — bắt buộc ở production (validator dưới + render.yaml/render.test.yaml + docker-smoke trong CI).
    jwt_secret: str = ""
    jwt_ttl_minutes: int = Field(
        default=480, ge=5, le=7 * 24 * 60
    )  # hết hạn thì đăng nhập lại (không có refresh token)
    # Tài khoản demo (ADR-006): JSON [{"email","password","role","display_name","vehicle_model"}].
    # Chỉ đặt ở .env local / dashboard hosting — KHÔNG commit giá trị. Trống = không seed.
    seed_users_json: str = ""
    local_operator_bootstrap: bool = False
    # ADR-007: vòng nền (bước simulator, TICK → tính lại lịch, hết hạn phê duyệt) — trạm tự vận hành theo thời
    # gian, không cần request. Mặc định TẮT cho local / test (đồng hồ thật làm test không tất định); deploy BẬT
    # (render*.yaml, docs/plan/56). Sự kiện vẫn luôn được xử lý ngay trong request dù bật hay tắt.
    control_loop_enabled: bool = False
    negotiation_profile: Literal["default", "demo"] = "default"
    # Trạm mô phỏng của backend (ADR-018, ADR-019 Phase 3): chỉ còn "hybrid" = HybridStation trên kernel dùng chung
    # với simulator (cần ev2gym). LiveStation đã xoá (docs/refactor/DELETION_MANIFEST.md).
    station_engine: Literal["hybrid"] = "hybrid"
    station_profile: str = Field(default="hybrid_9port", min_length=1)
    interactive_scenario: str = ""
    interactive_run_id: str = ""
    # Tra ID trong registry khi resolve cấu hình runtime.
    live_strategy: str = Field(default="M3a", min_length=1)
    interaction_mode: Literal["freeze", "continuous"] = "freeze"
    sim_time_scale: float = Field(default=1.0, gt=0, le=3600)  # 1 = thời gian thật; 60 = 1 phút thật = 1 giờ mô phỏng
    # DecisionTrace backend (ADR-019 Phase 4, quyết định 6): tóm tắt vận hành luôn vào DB (bảng decision_traces);
    # trace chi tiết (JSONL, một file / ngày) chỉ ghi khi đặt thư mục này — artifact có kiểm soát, không commit.
    decision_trace_dir: str = ""
    # PR-O4: comma list of `operational_v2`, `realtime_v3`, `bbf` (realtime_v3 also enables operational_v2; bbf also
    # enables realtime_v3). Registered at startup for Battle / T1 comparison in the R&D environment only. Empty = default
    # registry (B0 / M2b / M3a / M3b), behaviour unchanged. Rollback = unset.
    policy_packs: str = ""
    # PR-L1 (f6c109d): registry id of the LIVE policy in the R&D environment (e.g. RT3-C2, M3a-RCL; needs POLICY_PACKS);
    # `planning.policy_id` of station.yaml wins if set; empty ⇒ LIVE_STRATEGY. Never in production. Rollback = unset.
    live_policy_id: str = ""
    # PR-C1 (D-02 step 1): operator reset of the simulation run without a service restart (old run closed with history,
    # fresh run claimed). R&D environment only; default off ⇒ behaviour unchanged.
    simulation_reset_enabled: bool = False
    # Product Polish: comma list of policy ids offered in the Operator Battle catalog (presentation only; registry, Live
    # runtime and benchmarks unchanged; the Live policy is always offered). Empty = every registered policy (unchanged).
    battle_policy_ids: str = ""
    # ADR-008: chỉ đặt ở backend TEST để nhận URL preview của Vercel; production dùng cors_origins chính xác.
    cors_origin_regex: str = ""

    @field_validator("policy_packs")
    @classmethod
    def _known_policy_packs(cls, value: str) -> str:
        names = [n.strip() for n in value.split(",") if n.strip()]
        unknown = sorted(set(names) - set(POLICY_PACK_NAMES))
        if unknown:
            raise ValueError(f"POLICY_PACKS chỉ nhận {', '.join(POLICY_PACK_NAMES)}: {unknown}")
        return ",".join(names)

    @field_validator("live_policy_id")
    @classmethod
    def _live_eligible_policy(cls, value: str) -> str:
        if value and value not in RND_LIVE_POLICY_IDS:
            raise ValueError(
                f"LIVE_POLICY_ID chỉ nhận policy đã qua AB-3: {', '.join(RND_LIVE_POLICY_IDS)} (nhận {value!r})"
            )
        return value

    @model_validator(mode="after")
    def _no_policy_packs_in_production(self) -> "Settings":
        if self.app_env == "production" and (self.policy_packs or self.live_policy_id):
            raise ValueError("POLICY_PACKS / LIVE_POLICY_ID chỉ dùng cho test / dev (chưa duyệt cho production)")
        if self.app_env == "production" and self.live_strategy not in FROZEN_LIVE_STRATEGIES:
            # PR-L1 (QA-L1-04): defence in depth — production runs a frozen policy only, whatever the registry holds.
            raise ValueError(f"LIVE_STRATEGY ở production chỉ nhận {', '.join(FROZEN_LIVE_STRATEGIES)}")
        return self

    @model_validator(mode="after")
    def _require_secrets_in_production(self) -> "Settings":
        # Fail-fast: thiếu key trên hosting thì deploy fail ngay lúc khởi động,
        # thay vì app vẫn "healthy" rồi lỗi khi giám khảo gọi.
        if self.app_env != "production":
            return self
        if self.llm_provider == "openai" and not self.openai_api_key:
            raise ValueError("OPENAI_API_KEY is required when APP_ENV=production and LLM_PROVIDER=openai")
        if self.llm_provider == "mock":
            raise ValueError("LLM_PROVIDER=mock is for dev/test only — not allowed when APP_ENV=production")
        if self.asr_provider == "mock" or self.asr_fallback_provider == "mock":
            raise ValueError("ASR_PROVIDER=mock is for dev/test only — not allowed when APP_ENV=production")
        if self.negotiation_profile == "demo":
            raise ValueError("NEGOTIATION_PROFILE=demo is for isolated dev/test only")
        if self.agent_demo_services:
            raise ValueError("AGENT_DEMO_SERVICES is dev-only — turn it off in production")
        if len(self.jwt_secret) < 32:
            raise ValueError("JWT_SECRET (>= 32 characters) is required when APP_ENV=production")
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()


def demo_backend_enabled(settings: Settings) -> bool:
    return settings.app_env != "production" and getenv("CHARGEPILOT_DEMO_ENABLED") == "1"


def local_demo_personas_enabled(settings: Settings) -> bool:
    return demo_backend_enabled(settings) and settings.app_host in DEMO_LOOPBACK_HOSTS
