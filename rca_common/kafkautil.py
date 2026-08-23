"""Kafka / Redpanda helpers: topic bootstrap and consumer factory.

Consumers are configured for at-least-once delivery: auto-commit is disabled
and the ingestion workers commit offsets only after a successful ClickHouse
insert, which combined with ReplacingMergeTree(record_hash) makes replays
idempotent.
"""

from __future__ import annotations

import logging

logger = logging.getLogger(__name__)

TOPIC_LOGS = "otel_logs"
TOPIC_METRICS = "otel_metrics"
TOPIC_TRACES = "otel_traces"
ALL_TOPICS = [TOPIC_LOGS, TOPIC_METRICS, TOPIC_TRACES]


def ensure_topics(
    topics: list[str] | None = None,
    num_partitions: int = 1,
    replication_factor: int = 1,
    timeout: float = 30.0,
) -> None:
    """Create the telemetry topics if they do not exist yet (idempotent)."""
    from confluent_kafka.admin import AdminClient, NewTopic

    from rca_common.config import get_settings

    topics = topics or ALL_TOPICS
    admin = AdminClient({"bootstrap.servers": get_settings().kafka_brokers})
    new_topics = [
        NewTopic(t, num_partitions=num_partitions, replication_factor=replication_factor)
        for t in topics
    ]
    futures = admin.create_topics(new_topics, request_timeout=timeout)
    for topic, future in futures.items():
        try:
            future.result()
            logger.info("created kafka topic %s", topic)
        except Exception as exc:  # noqa: BLE001 - inspect broker error string
            if "already exists" in str(exc).lower() or "TOPIC_ALREADY_EXISTS" in str(exc):
                continue
            raise


def make_consumer(group_id: str, topics: list[str]):
    """Build a consumer with manual offset commits (at-least-once)."""
    from confluent_kafka import Consumer

    from rca_common.config import get_settings

    consumer = Consumer(
        {
            "bootstrap.servers": get_settings().kafka_brokers,
            "group.id": group_id,
            "enable.auto.commit": False,
            "auto.offset.reset": "earliest",
            "session.timeout.ms": 30000,
        }
    )
    consumer.subscribe(topics)
    return consumer
