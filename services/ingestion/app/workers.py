"""Kafka -> ClickHouse ingestion workers.

One worker process per signal (logs / metrics / traces), selected with
``--signal``. Delivery semantics: manual offset commits strictly after a
successful insert (at-least-once), made idempotent by
ReplacingMergeTree(record_hash) on the ClickHouse side.

The logs worker additionally runs Drain3 template mining at ingestion time
and persists the learned state to disk, so error templates are available for
dashboards even outside RCA runs.
"""

from __future__ import annotations

import logging
import os
import time

from app import decode
from rca_common import ch, kafkautil
from rca_common.drainx import TemplateMinerFacade

logger = logging.getLogger("ingestion")

FLUSH_INTERVAL_S = 2.0
FLUSH_BATCH_SIZE = 500
POLL_TIMEOUT_S = 1.0


def _decode_fn(signal: str):
    return {
        "logs": decode.decode_logs,
        "metrics": decode.decode_metrics,
        "traces": decode.decode_traces,
    }[signal]


def run_worker(signal: str) -> None:
    decode_fn = _decode_fn(signal)
    topic = {
        "logs": kafkautil.TOPIC_LOGS,
        "metrics": kafkautil.TOPIC_METRICS,
        "traces": kafkautil.TOPIC_TRACES,
    }[signal]

    kafkautil.ensure_topics([topic])
    consumer = kafkautil.make_consumer(f"ingestion-{signal}", [topic])

    miner: TemplateMinerFacade | None = None
    templates_buffer: list[dict] = []
    if signal == "logs":
        state_path = os.environ.get("DRAIN_STATE_PATH") or None
        miner = TemplateMinerFacade(persist_path=state_path)
        logger.info("drain3 miner ready (drain3=%s)", miner.uses_drain3)

    rows: list[dict] = []
    last_msg = None
    last_flush = time.monotonic()

    logger.info("ingestion worker '%s' consuming %s", signal, topic)
    while True:
        messages = consumer.consume(num_messages=100, timeout=POLL_TIMEOUT_S)
        for message in messages:
            if message.error():
                logger.warning("kafka error: %s", message.error())
                continue
            try:
                decoded = decode_fn(message.value())
            except Exception:  # noqa: BLE001 - malformed record: log & skip
                logger.exception("failed to decode kafka payload (%d bytes)", len(message.value()))
                continue
            if miner is not None:
                for row in decoded:
                    template_id, template = miner.add(row["body"])
                    row["template_id"] = template_id
                    templates_buffer.append(
                        {
                            "service": row["service"],
                            "template_id": template_id,
                            "template": template,
                            "sample": row["body"][:500],
                            "first_seen": row["timestamp"],
                            "last_seen": row["timestamp"],
                        }
                    )
            rows.extend(decoded)
            last_msg = message

        now = time.monotonic()
        if rows and (len(rows) >= FLUSH_BATCH_SIZE or now - last_flush >= FLUSH_INTERVAL_S):
            _flush(signal, rows, templates_buffer)
            rows = []
            templates_buffer = []
            last_flush = now
            if last_msg is not None:
                _commit(consumer, last_msg)
                last_msg = None


def _flush(signal: str, rows: list[dict], templates: list[dict]) -> None:
    table = {"logs": "logs", "metrics": "metrics", "traces": "spans"}[signal]
    ch.insert_rows(table, rows)
    if templates:
        ch.insert_rows("log_templates", templates)
    logger.debug("flushed %d %s rows", len(rows), signal)


def _commit(consumer, message) -> None:
    from confluent_kafka import TopicPartition

    consumer.commit(
        offsets=[TopicPartition(message.topic(), message.partition(), message.offset() + 1)],
        asynchronous=False,
    )
