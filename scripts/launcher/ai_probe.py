"""Explicit, bounded connectivity probe through the existing LLM router."""

import asyncio
import sys
from pathlib import Path

from src.services.llm import get_llm

if __name__ == "__main__":
    task = sys.argv[1]
    if task == "asr":
        from src.config import get_settings
        from src.services.speech import _run_provider

        try:
            settings = get_settings()
            result = asyncio.run(
                _run_provider(settings.asr_provider, Path(sys.argv[2]).read_bytes(), sys.argv[3], settings)
            )
            success = bool(result.strip())
        except Exception:
            success = False
        raise SystemExit(0 if success else 1)
    if task not in {"classify", "generate"}:
        raise SystemExit(2)
    try:
        llm = get_llm(task)
        result = llm.bind(max_tokens=8).invoke("Reply with OK.")
        success = bool(result.content)
    except Exception:
        success = False
    raise SystemExit(0 if success else 1)
