"""Prompt template model and registry."""

from __future__ import annotations

from pathlib import Path
from typing import Dict, Optional

import yaml
from pydantic import BaseModel, Field


class PromptTemplate(BaseModel):
    prompt_id: str
    version: str
    description: str = ""
    system: str
    developer: str | None = None
    user_template: str
    output_schema_name: str
    component_rules: str = ""

    def render_system(self) -> str:
        from prompt_framework.templates import render_system

        return render_system(self.system, self.component_rules, self.developer)

    def render_user(self, **variables: object) -> str:
        return self.user_template.format(**variables)


class PromptRegistry:
    def __init__(self) -> None:
        self._prompts: Dict[str, PromptTemplate] = {}

    def register(self, template: PromptTemplate) -> None:
        self._prompts[template.prompt_id] = template

    def get(self, prompt_id: str) -> PromptTemplate:
        if prompt_id not in self._prompts:
            raise KeyError(f"Unknown prompt_id: {prompt_id}")
        return self._prompts[prompt_id]

    def list_ids(self) -> list[str]:
        return sorted(self._prompts.keys())

    @classmethod
    def from_directory(cls, root: Path) -> "PromptRegistry":
        registry = cls()
        if not root.is_dir():
            return registry
        for path in sorted(root.rglob("*.yaml")):
            data = yaml.safe_load(path.read_text(encoding="utf-8"))
            if not isinstance(data, dict):
                continue
            registry.register(PromptTemplate.model_validate(data))
        return registry
