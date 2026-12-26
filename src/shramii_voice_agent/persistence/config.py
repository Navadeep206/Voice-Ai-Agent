"""Database connection settings loaded from the process environment."""

from __future__ import annotations

import os
from dataclasses import dataclass, field

from dotenv import load_dotenv


@dataclass(frozen=True, slots=True)
class DatabaseConfig:
    postgres_dsn: str = field(repr=False)
    mongodb_uri: str = field(repr=False)
    mongodb_database: str

    def __post_init__(self) -> None:
        for name in ("postgres_dsn", "mongodb_uri", "mongodb_database"):
            value = getattr(self, name).strip()
            if not value:
                raise ValueError(f"{name} cannot be blank")
            object.__setattr__(self, name, value)

    @classmethod
    def from_environment(cls) -> DatabaseConfig:
        load_dotenv(override=False)
        values = {
            "POSTGRES_DSN": os.environ.get("POSTGRES_DSN", "").strip(),
            "MONGODB_URI": os.environ.get("MONGODB_URI", "").strip(),
            "MONGODB_DATABASE": os.environ.get("MONGODB_DATABASE", "").strip(),
        }
        missing = [name for name, value in values.items() if not value]
        if missing:
            raise ValueError("Database setup needs these environment variables: " + ", ".join(missing))
        return cls(
            postgres_dsn=values["POSTGRES_DSN"],
            mongodb_uri=values["MONGODB_URI"],
            mongodb_database=values["MONGODB_DATABASE"],
        )
