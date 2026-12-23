"""Persistent event journal for successful contract calls."""

from copy import deepcopy
from typing import Any


class EventLog:
    def __init__(self) -> None:
        self._events: list[dict[str, Any]] = []

    def emit(self, event: dict[str, Any]) -> None:
        self._events.append(deepcopy(event))

    def query(self, **filters: Any) -> list[dict[str, Any]]:
        return deepcopy(
            [
                event
                for event in self._events
                if all(event.get(key) == value for key, value in filters.items())
            ]
        )

    def snapshot(self) -> list[dict[str, Any]]:
        return deepcopy(self._events)

    def revert(self, snapshot: list[dict[str, Any]]) -> None:
        self._events = deepcopy(snapshot)

    def all(self) -> list[dict[str, Any]]:
        return deepcopy(self._events)
