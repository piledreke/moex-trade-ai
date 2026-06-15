"""Run a registered prompt through an LLM client with validation."""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from enum import Enum
from typing import Any, Callable, Optional, Protocol

from pydantic import BaseModel, ValidationError

from prompt_framework.base import PromptRegistry, PromptTemplate
from prompt_framework.json_extract import JSONExtractError, extract_json_object
from prompt_framework.logging import LLMCallRecord, hash_payload
from prompt_framework.schemas.common import get_schema


class ValidationStatus(str, Enum):
    OK = "ok"
    INVALID_JSON = "invalid_json"
    SCHEMA_ERROR = "schema_error"
    API_ERROR = "api_error"
    DISABLED = "disabled"


class LLMClientProtocol(Protocol):
    def chat(self, messages: list[dict[str, str]], **kwargs: Any) -> str | None: ...


@dataclass
class LLMRunResult:
    ok: bool
    validation_status: ValidationStatus
    parsed: BaseModel | None = None
    raw_text: str = ""
    error: str = ""
    record: LLMCallRecord | None = None


def _env_float(name: str, default: float) -> float:
    try:
        return float(os.environ.get(name, default))
    except (TypeError, ValueError):
        return default


def _env_int(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name, default))
    except (TypeError, ValueError):
        return default


def run_prompt(
    registry: PromptRegistry,
    prompt_id: str,
    user_vars: dict[str, Any],
    client: LLMClientProtocol,
    *,
    component: str = "unknown",
    model: str = "",
    enabled: bool = True,
    max_retries: int | None = None,
    temperature: float | None = None,
    on_call: Callable[[LLMCallRecord], None] | None = None,
) -> LLMRunResult:
    if not enabled:
        return LLMRunResult(ok=False, validation_status=ValidationStatus.DISABLED)

    tpl = registry.get(prompt_id)
    retries = max_retries if max_retries is not None else _env_int("LLM_MAX_RETRIES", 2)
    temp = temperature if temperature is not None else _env_float("LLM_TEMPERATURE", 0.1)

    system = tpl.render_system()
    user = tpl.render_user(**user_vars)
    messages = [
        {"role": "system", "content": system},
        {"role": "user", "content": user},
    ]
    input_hash = hash_payload({"prompt_id": prompt_id, "version": tpl.version, "user": user_vars})

    record = LLMCallRecord(
        component=component,
        prompt_id=prompt_id,
        prompt_version=tpl.version,
        model=model,
        input_hash=input_hash,
        request_json=json.dumps(messages, ensure_ascii=False),
    )

    last_error = ""
    raw = ""
    for attempt in range(max(1, retries + 1)):
        try:
            raw = client.chat(messages, temperature=temp) or ""
            record.response_text = raw
            if not raw.strip():
                last_error = "empty response"
                continue
            data = extract_json_object(raw)
            record.parsed_json = json.dumps(data, ensure_ascii=False)
            schema_cls = get_schema(tpl.output_schema_name)
            parsed = schema_cls.model_validate(data)
            record.validation_status = ValidationStatus.OK.value
            record.truncated()
            if on_call:
                on_call(record)
            return LLMRunResult(
                ok=True,
                validation_status=ValidationStatus.OK,
                parsed=parsed,
                raw_text=raw,
                record=record,
            )
        except JSONExtractError as exc:
            last_error = str(exc)
            record.validation_status = ValidationStatus.INVALID_JSON.value
            record.validation_error = last_error
        except ValidationError as exc:
            last_error = str(exc)
            record.validation_status = ValidationStatus.SCHEMA_ERROR.value
            record.validation_error = last_error
        except Exception as exc:
            last_error = str(exc)
            record.validation_status = ValidationStatus.API_ERROR.value
            record.validation_error = last_error
            break

    record.validation_error = last_error
    record.truncated()
    if on_call:
        on_call(record)

    status = ValidationStatus.API_ERROR
    if "json" in last_error.lower() or record.validation_status == ValidationStatus.INVALID_JSON.value:
        status = ValidationStatus.INVALID_JSON
    elif record.validation_status == ValidationStatus.SCHEMA_ERROR.value:
        status = ValidationStatus.SCHEMA_ERROR

    return LLMRunResult(
        ok=False,
        validation_status=status,
        raw_text=raw,
        error=last_error,
        record=record,
    )
