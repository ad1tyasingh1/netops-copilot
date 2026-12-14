"""Dual-mode LLM Client: Azure AI Foundry / Azure OpenAI + Deterministic Local Engine.

When AZURE_AI_FOUNDRY_ENDPOINT and AZURE_OPENAI_API_KEY are set, dispatches
Chat Completions requests directly to Azure AI Foundry. Otherwise, runs a fast,
zero-cost, deterministic reasoning adapter so the full workflow and CI evals
work reliably offline.
"""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from typing import Any

from .config import AppConfig


class AzureFoundryClient:
    """Thin, dependency-free REST client for Azure AI Foundry with local fallback."""

    def __init__(self, config: AppConfig) -> None:
        self.config = config

    def complete_json(self, system_prompt: str, user_prompt: str, fallback_payload: dict[str, Any]) -> dict[str, Any]:
        """Call Azure AI Foundry Chat Completions or return structured fallback."""
        if not self.config.is_azure_live:
            return {
                **fallback_payload,
                "_provider": "local-deterministic-simulator",
            }

        endpoint = self.config.azure_foundry_endpoint.rstrip("/")
        url = (
            f"{endpoint}/openai/deployments/{self.config.azure_openai_deployment}"
            f"/chat/completions?api-version={self.config.azure_api_version}"
        )
        body = json.dumps(
            {
                "messages": [
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_prompt},
                ],
                "temperature": 0.1,
                "response_format": {"type": "json_object"},
            }
        ).encode("utf-8")

        req = urllib.request.Request(
            url,
            data=body,
            headers={
                "Content-Type": "application/json",
                "api-key": self.config.azure_openai_api_key,
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=20) as resp:
                data = json.loads(resp.read().decode("utf-8"))
                content = data["choices"][0]["message"]["content"]
                parsed = json.loads(content)
                parsed["_provider"] = f"azure-ai-foundry:{self.config.azure_openai_deployment}"
                return parsed
        except (urllib.error.URLError, KeyError, json.JSONDecodeError) as exc:
            return {
                **fallback_payload,
                "_provider": f"local-fallback (azure error: {exc})",
            }
