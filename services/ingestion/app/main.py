"""Entry point: ``python -m app.main --signal logs|metrics|traces``."""

from __future__ import annotations

import argparse
import logging

from app.workers import run_worker


def main() -> None:
    parser = argparse.ArgumentParser(description="OTLP -> ClickHouse ingestion worker")
    parser.add_argument("--signal", required=True, choices=["logs", "metrics", "traces"])
    args = parser.parse_args()

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )
    run_worker(args.signal)


if __name__ == "__main__":
    main()
