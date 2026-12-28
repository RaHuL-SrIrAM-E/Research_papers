"""OpenAI Responses API over the standard library. No SDK needed."""

import asyncio
import json
import os
import urllib.error
import urllib.request
from typing import Any

from .config import ConfigError, ModelConfig
from .llm import (
    Item,
    LLMError,
    LLMRateLimit,
    LLMRequest,
    LLMResponse,
    LLMServerError,
    LLMTimeout,
    Usage,
    message,
)


def encode_item(item: Item) -> dict[str, Any]:
    if item["type"] == "message":
        return {"role": item["role"], "content": item["text"]}
    if item["type"] == "tool_call":
        keys = ("call_id", "name", "arguments")
        return {"type": "function_call", **{k: item[k] for k in keys}}
    if item["type"] == "tool_result":
        return {
            "type": "function_call_output",
            "call_id": item["call_id"],
            "output": item["output"],
        }
    return item["data"]


def build_body(config: ModelConfig, request: LLMRequest) -> dict[str, Any]:
    # An assistant message is already held verbatim as an opaque item.
    body: dict[str, Any] = {
        "model": config.model,
        "instructions": request.system,
        "input": [encode_item(i) for i in request.items if not i.get("replayed")],
        "store": False,
        "include": ["reasoning.encrypted_content"],
        "reasoning": {"effort": config.reasoning_effort},
        "max_output_tokens": config.max_output_tokens,
    }
    if config.temperature is not None:
        body["temperature"] = config.temperature
    if request.tools:
        body["tools"] = [
            {
                "type": "function",
                "name": t.name,
                "description": t.description,
                "parameters": t.parameters,
                "strict": False,
            }
            for t in request.tools
        ]
    if request.response_schema:
        body["text"] = {
            "format": {
                "type": "json_schema",
                "name": "result",
                "schema": request.response_schema,
                "strict": True,
            }
        }
    return body


def parse_response(data: dict[str, Any], request_id: str | None) -> LLMResponse:
    if data.get("error"):
        raise LLMError(f"provider error: {data['error']}")
    items: list[Item] = []
    for output in data.get("output", []):
        if output["type"] == "function_call":
            items.append(
                {
                    "type": "tool_call",
                    "call_id": output["call_id"],
                    "name": output["name"],
                    "arguments": output["arguments"],
                }
            )
            continue
        items.append({"type": "opaque", "data": output})
        if output["type"] == "message":
            text = "".join(
                c.get("text", "") for c in output.get("content", []) if c["type"] == "output_text"
            )
            items.append({**message("assistant", text), "replayed": True})
    usage = data.get("usage") or {}
    in_details = usage.get("input_tokens_details") or {}
    out_details = usage.get("output_tokens_details") or {}
    return LLMResponse(
        items,
        Usage(
            input_tokens=usage.get("input_tokens", 0),
            output_tokens=usage.get("output_tokens", 0),
            cached_input_tokens=in_details.get("cached_tokens", 0),
            cache_write_tokens=in_details.get("cache_write_tokens", 0),
            reasoning_tokens=out_details.get("reasoning_tokens", 0),
        ),
        data.get("model", ""),
        request_id,
        data.get("status", "completed"),
    )


class OpenAIResponsesClient:
    def __init__(self, config: ModelConfig):
        key = os.environ.get(config.api_key_env)
        if not key:
            raise ConfigError(f"set the {config.api_key_env} environment variable")
        self.config = config
        self._key = key
        self.url = config.base_url.rstrip("/") + "/responses"

    def _post(self, body: dict[str, Any]) -> LLMResponse:
        request = urllib.request.Request(
            self.url,
            data=json.dumps(body).encode(),
            headers={"Authorization": f"Bearer {self._key}", "Content-Type": "application/json"},
        )
        try:
            with urllib.request.urlopen(request, timeout=self.config.request_timeout_sec) as reply:
                return parse_response(json.load(reply), reply.headers.get("x-request-id"))
        except urllib.error.HTTPError as error:
            detail = error.read().decode(errors="replace")[:500].replace(self._key, "***")
            text = f"HTTP {error.code}: {detail}"
            header = error.headers.get("retry-after") if error.headers else None
            retry_after = float(header) if header and header.replace(".", "").isdigit() else None
            if error.code == 429 and "insufficient_quota" not in detail:
                raise LLMRateLimit(text, retry_after=retry_after) from None
            if error.code >= 500 or error.code == 408:
                raise LLMServerError(text, retry_after=retry_after) from None
            raise LLMError(text) from None
        except TimeoutError:
            raise LLMTimeout("request timed out") from None
        except (urllib.error.URLError, ConnectionError) as error:
            raise LLMServerError(f"connection failed: {error}") from None

    async def complete(self, request: LLMRequest) -> LLMResponse:
        return await asyncio.to_thread(self._post, build_body(self.config, request))
