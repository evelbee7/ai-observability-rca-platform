"""Runtime failure injection for generator services.

The chaos orchestrator (and the benchmark behind it) toggles these modes over
the ``/admin/failure`` endpoint. Modes map 1:1 to the fault-injection
scenarios:

- ``errors`` — raise exceptions at ``rate`` (produces stack traces in logs)
- ``slow``   — add ``latency_ms`` before handling (latency propagation)
- ``cpu``    — burn ``cpu_ms`` of CPU per request (CPU starvation)
- ``leak``   — allocate ``leak_mb`` per request and never free (memory leak)
"""

from __future__ import annotations

import asyncio
import logging
import random
import time

from rca_common.schemas import FailureMode, FailureSpec

logger = logging.getLogger(__name__)


class SimulatedFailure(RuntimeError):
    """A deliberately injected failure — lands in logs with a stack trace."""


class DownstreamError(RuntimeError):
    """A downstream call failed (timeout / connection / 5xx)."""


class FailureState:
    """Mutable per-process failure configuration + leak pool."""

    def __init__(self, service: str) -> None:
        self.service = service
        self.spec = FailureSpec()
        self._leak_pool = bytearray()

    def update(self, spec: FailureSpec) -> None:
        self.spec = spec
        logger.warning(
            "failure mode updated",
            extra={"context": {"service": self.service, "mode": spec.mode.value}},
        )

    def reset(self) -> None:
        self.spec = FailureSpec()
        self._leak_pool.clear()
        logger.warning("failure mode reset", extra={"context": {"service": self.service}})

    @property
    def leaked_mb(self) -> float:
        return len(self._leak_pool) / (1024 * 1024)

    async def apply(self) -> None:
        """Apply the active failure mode to the current request."""
        mode = self.spec.mode
        if mode == FailureMode.SLOW:
            delay_s = self.spec.latency_ms / 1000.0
            # Small jitter so graphs look organic rather than perfectly flat.
            await asyncio.sleep(delay_s * random.uniform(0.8, 1.2))
        elif mode == FailureMode.CPU:
            await _burn_cpu_async(self.spec.cpu_ms)
        elif mode == FailureMode.LEAK:
            self._leak_pool.extend(b"\x00" * int(self.spec.leak_mb * 1024 * 1024))
            logger.warning(
                "memory leaked",
                extra={
                    "context": {
                        "service": self.service,
                        "leaked_mb": round(self.leaked_mb, 1),
                    }
                },
            )
        elif mode == FailureMode.ERRORS:
            if random.random() < self.spec.rate:
                raise SimulatedFailure(
                    f"{self.service}: simulated internal failure "
                    f"(mode=errors, rate={self.spec.rate})"
                )

    def maybe_baseline_error(self, rate: float) -> None:
        """Rare organic business error so the steady state is not sterile."""
        if random.random() < rate:
            raise SimulatedFailure(f"{self.service}: business error (insufficient quota)")


async def _burn_cpu_async(ms: int) -> None:
    await asyncio.to_thread(_burn_cpu, ms)


def _burn_cpu(ms: int) -> None:
    deadline = time.perf_counter() + ms / 1000.0
    counter = 0
    while time.perf_counter() < deadline:
        counter += 1
    logger.debug("cpu burn finished", extra={"context": {"iterations": counter}})
