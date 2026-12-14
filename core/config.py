"""Configuration management for NetOps Copilot.

Supports live Azure AI Foundry / Azure OpenAI endpoints when environment variables
are configured, and falls back gracefully to a deterministic local engine for
offline development, automated CI evaluation, and zero-cost interview demos.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")


@dataclass(frozen=True)
class AppConfig:
    """Immutable application runtime configuration."""

    azure_foundry_endpoint: str
    azure_openai_api_key: str
    azure_openai_deployment: str
    azure_api_version: str
    power_automate_webhook_url: str
    db_path: Path
    sop_path: Path
    seed_alarms_path: Path
    confidence_hitl_threshold: float = 0.80

    @property
    def is_azure_live(self) -> bool:
        """Return True when both Azure endpoint and API key are configured."""
        return bool(self.azure_foundry_endpoint and self.azure_openai_api_key)


def load_config() -> AppConfig:
    """Load configuration from environment variables with safe local defaults."""
    return AppConfig(
        azure_foundry_endpoint=os.getenv("AZURE_AI_FOUNDRY_ENDPOINT", "").strip(),
        azure_openai_api_key=os.getenv("AZURE_OPENAI_API_KEY", "").strip(),
        azure_openai_deployment=os.getenv("AZURE_OPENAI_DEPLOYMENT", "gpt-4o").strip(),
        azure_api_version=os.getenv("AZURE_OPENAI_API_VERSION", "2024-10-21").strip(),
        power_automate_webhook_url=os.getenv("POWER_AUTOMATE_WEBHOOK_URL", "").strip(),
        db_path=Path(os.getenv("NETOPS_DB_PATH", str(BASE_DIR / "data" / "netops_telemetry.db"))),
        sop_path=BASE_DIR / "data" / "sop_runbooks.json",
        seed_alarms_path=BASE_DIR / "data" / "seed_alarms.json",
    )
