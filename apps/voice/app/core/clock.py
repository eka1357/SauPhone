"""Clocks for hunts: real time scaled by DEMO_SPEED, and a virtual clock for deterministic tests.

Workers never call `asyncio.sleep` directly. They call `clock.sleep_until(at_ms)` where `at_ms` is
milliseconds since the hunt started, so the same scenario runs in 30 real seconds, at 4x speed or
instantly in a test, and events keep the same relative order.
"""

from __future__ import annotations

import asyncio
import heapq
import itertools
import time
from datetime import UTC, datetime, timedelta
from typing import Protocol


class Clock(Protocol):
    """Time source shared by the orchestrator and its workers."""

    def elapsed_ms(self) -> float:
        """Milliseconds of scenario time since the hunt started."""
        ...

    def wall_now(self) -> datetime:
        """UTC timestamp for events: hunt start plus scenario time."""
        ...

    async def sleep_until(
        self,
        at_ms: float,
        *,
        key: tuple[int, ...] = (),
        interrupt: asyncio.Event | None = None,
    ) -> bool:
        """Wait until scenario time `at_ms`. Returns True if `interrupt` fired first."""
        ...


class RealClock:
    """Real time, optionally sped up (`speed` of 2 plays a 30 s scenario in 15 s)."""

    def __init__(self, speed: float = 1.0, start_wall: datetime | None = None) -> None:
        if speed <= 0:
            raise ValueError("speed must be positive")
        self._speed = speed
        self._t0 = time.monotonic()
        self._start_wall = start_wall or datetime.now(UTC)

    def restart(self) -> None:
        """Start scenario time now (called when the hunt actually begins)."""
        self._t0 = time.monotonic()
        self._start_wall = datetime.now(UTC)

    def elapsed_ms(self) -> float:
        return (time.monotonic() - self._t0) * 1000.0 * self._speed

    def wall_now(self) -> datetime:
        return self._start_wall + timedelta(milliseconds=self.elapsed_ms())

    async def sleep_until(
        self,
        at_ms: float,
        *,
        key: tuple[int, ...] = (),
        interrupt: asyncio.Event | None = None,
    ) -> bool:
        del key
        if interrupt is not None and interrupt.is_set():
            return True
        delay = max(0.0, (at_ms - self.elapsed_ms()) / 1000.0 / self._speed)
        if interrupt is None:
            await asyncio.sleep(delay)
            return False
        try:
            await asyncio.wait_for(interrupt.wait(), timeout=delay)
        except TimeoutError:
            return False
        return True


class VirtualClock:
    """Deterministic clock: time only moves when `run_until_idle` advances it.

    Waiters that wake at the same instant run in `key` order (call sequence, step index), one at a
    time, with the loop settled in between. That makes event order reproducible.
    """

    def __init__(self, start_wall: datetime) -> None:
        self._start_wall = start_wall
        self._now_ms = 0.0
        self._counter = itertools.count()
        self._heap: list[tuple[float, tuple[int, ...], int, asyncio.Future[bool]]] = []

    def elapsed_ms(self) -> float:
        return self._now_ms

    def wall_now(self) -> datetime:
        return self._start_wall + timedelta(milliseconds=self._now_ms)

    async def sleep_until(
        self,
        at_ms: float,
        *,
        key: tuple[int, ...] = (),
        interrupt: asyncio.Event | None = None,
    ) -> bool:
        if interrupt is not None and interrupt.is_set():
            return True
        if at_ms <= self._now_ms:
            return False
        loop = asyncio.get_running_loop()
        future: asyncio.Future[bool] = loop.create_future()
        heapq.heappush(self._heap, (at_ms, key, next(self._counter), future))
        watcher: asyncio.Task[None] | None = None
        if interrupt is not None:
            watcher = asyncio.ensure_future(self._watch(interrupt, future))
        try:
            return await future
        finally:
            if watcher is not None:
                watcher.cancel()

    @staticmethod
    async def _watch(interrupt: asyncio.Event, future: asyncio.Future[bool]) -> None:
        await interrupt.wait()
        if not future.done():
            future.set_result(True)

    async def _settle(self) -> None:
        for _ in range(25):
            await asyncio.sleep(0)

    async def run_until_idle(self, *, limit_ms: float = 3_600_000.0) -> None:
        """Advance virtual time until no waiter is left (or `limit_ms` is reached)."""
        await self._settle()
        while True:
            while self._heap and self._heap[0][3].done():
                heapq.heappop(self._heap)
            if not self._heap:
                return
            next_ms = self._heap[0][0]
            if next_ms > limit_ms:
                return
            self._now_ms = max(self._now_ms, next_ms)
            while self._heap and self._heap[0][0] <= self._now_ms:
                _, _, _, future = heapq.heappop(self._heap)
                if not future.done():
                    future.set_result(False)
                    await self._settle()
