"""Shared library for the RCA platform services.

Every service (generators, ingestion, detector, engine, chaos, api) installs
this package and reuses configuration, storage access, LLM client, telemetry
bootstrap and domain schemas from here.

Heavy third-party drivers (clickhouse-connect, confluent-kafka, openai,
drain3, opentelemetry, psutil) are imported lazily inside functions so that
pure-logic modules (schemas, stats, budget, prompts) stay importable — and
unit-testable — in minimal environments.
"""
