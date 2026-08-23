"""Central environment-driven configuration.

Field names map to uppercase environment variables (``ch_host`` -> ``CH_HOST``).
docker-compose injects container-internal values; ``.env`` (see
``.env.example``) covers running scripts and the benchmark from the host.
"""

from __future__ import annotations

from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env", env_file_encoding="utf-8", extra="ignore"
    )

    # --- ClickHouse ---------------------------------------------------------
    ch_host: str = "localhost"
    ch_port: int = 8123
    ch_db: str = "observability"
    ch_user: str = "default"
    ch_password: str = ""

    # --- Kafka / Redpanda ---------------------------------------------------
    kafka_brokers: str = "localhost:9092"
    kafka_group_prefix: str = "ingestion"

    # --- LLM provider (any OpenAI-compatible endpoint) ----------------------
    llm_base_url: str = "http://localhost:11434/v1"
    llm_model: str = "qwen2.5:7b-instruct"
    llm_api_key: str = "ollama"  # ignored by Ollama, required by the openai client
    llm_timeout_s: int = 180
    llm_temperature: float = 0.1

    # --- RCA engine -----------------------------------------------------------
    rca_engine_url: str = "http://localhost:8020"
    rca_context_token_budget: int = 8000  # approximate tokens, ~4 chars each

    # --- Anomaly detector ---------------------------------------------------
    detector_interval_s: int = 30
    detector_z_threshold: float = 3.0
    detector_min_samples: int = 8  # minimum baseline minutes before scoring
    detector_error_rate_jump: float = 0.15  # absolute jump over baseline
    detector_error_rate_abs: float = 0.10  # ... and at least this absolute rate
    detector_incident_cooldown_s: int = 600  # debounce per service

    # --- Chaos / toxiproxy ----------------------------------------------------
    chaos_url: str = "http://localhost:8010"
    toxiproxy_url: str = "http://localhost:8474"

    # --- Demo application -----------------------------------------------------
    traffic_rps: float = 5.0
    order_url: str = "http://localhost:8001"

    # --- Migrations -----------------------------------------------------------
    migrations_dir: str = "db/migrations"


@lru_cache
def get_settings() -> Settings:
    return Settings()
