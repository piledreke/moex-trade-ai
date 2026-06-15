"""Global prompt registry singleton."""

from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path

from prompt_framework.base import PromptRegistry
from prompt_framework.schemas.common import get_schema


_DEFAULT_PROMPTS = Path(__file__).resolve().parent / "prompts"


@lru_cache(maxsize=1)
def get_registry() -> PromptRegistry:
    return load_registry()


def clear_registry_cache() -> None:
    get_registry.cache_clear()


def load_registry(path: Path | None = None) -> PromptRegistry:
    root = path or Path(os.environ.get("PROMPT_REGISTRY_PATH", str(_DEFAULT_PROMPTS)))
    registry = PromptRegistry.from_directory(root)
    for prompt_id in registry.list_ids():
        tpl = registry.get(prompt_id)
        get_schema(tpl.output_schema_name)  # fail-fast
    return registry
