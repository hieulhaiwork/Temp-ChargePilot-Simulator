"""Dành cho AI module phía vận hành và cư dân: AI-1 negotiation, AI-4 intent/grounding/render (ADR-019).

Chat cư dân (LangGraph ReAct + HITL) nằm ở `src/llm_chat/`; LLM provider dùng chung ở `src/services/llm.py`.
Grounding hiện hành dùng deterministic typed templates (`copilot_render.py`) và output-only `src/llm_chat/guardrails.py`
(`GroundingGate.verify` trong `copilot_grounding.py` chưa nối caller tự động).
Ranh giới (khoá ở `tests/test_architecture.py`): chỉ đi qua `src/services`, không tạo `Command`, không bypass Guard,
không chạm DB / actuator / simulator / optimizer trực tiếp.
"""
