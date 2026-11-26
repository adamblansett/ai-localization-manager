import asyncio
from collections import defaultdict
from collections.abc import AsyncIterator
from typing import Any


class JobEventBus:
    """In-process asyncio pub/sub broadcasting background job updates over SSE."""

    def __init__(self) -> None:
        self._subscribers: dict[str, set[asyncio.Queue[dict[str, Any]]]] = defaultdict(set)

    async def publish(self, project_id: str, payload: dict[str, Any]) -> None:
        for queue in list(self._subscribers.get(project_id, ())):
            await queue.put(payload)

    async def subscribe(self, project_id: str) -> AsyncIterator[dict[str, Any]]:
        queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue()
        self._subscribers[project_id].add(queue)
        try:
            while True:
                event = await queue.get()
                yield event
        finally:
            self._subscribers[project_id].discard(queue)


job_event_bus = JobEventBus()
