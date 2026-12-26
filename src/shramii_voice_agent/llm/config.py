"""Validated environment configuration for the optional Gemini model adapter."""

from __future__ import annotations

import os
from dataclasses import dataclass, field

from dotenv import load_dotenv


@dataclass(frozen=True, slots=True)
class GeminiModelConfig:
    model_name: str
    api_key: str = field(repr=False)

    def __post_init__(self) -> None:
        model_name = self.model_name.strip()
        api_key = self.api_key.strip()
        if not model_name:
            raise ValueError("model_name cannot be blank")
        if not api_key:
            raise ValueError("api_key cannot be blank")
        object.__setattr__(self, "model_name", model_name)
        object.__setattr__(self, "api_key", api_key)

    @classmethod
    def from_environment(cls) -> GeminiModelConfig:
        """Load explicit values without reading or printing local secret files."""
        load_dotenv(override=False)
        model_name = os.environ.get("SHRAMII_GEMINI_MODEL", "").strip()
        api_key = os.environ.get("GEMINI_API_KEY", "").strip()
        missing = [
            name for name, value in (
                ("SHRAMII_GEMINI_MODEL", model_name),
                ("GEMINI_API_KEY", api_key),
            ) if not value
        ]
        if missing:
            raise ValueError(
                "Optional Gemini extraction needs these environment variables: "
                + ", ".join(missing)
            )
        return cls(model_name=model_name, api_key=api_key)
