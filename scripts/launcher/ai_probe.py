"""Explicit, bounded connectivity probe through the existing LLM router."""

import sys

from src.services.llm import get_llm

if __name__ == "__main__":
    task = sys.argv[1]
    if task not in {"classify", "generate"}:
        raise SystemExit(2)
    try:
        llm = get_llm(task)
        result = llm.bind(max_tokens=8).invoke("Reply with OK.")
        success = bool(result.content)
    except Exception:
        success = False
    raise SystemExit(0 if success else 1)
