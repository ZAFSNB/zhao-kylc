"""Key-value world state with deterministic snapshots and rollback."""

from copy import deepcopy
from typing import Any


class StateStore:
    """Store account records, contract code, and contract storage."""

    def __init__(self) -> None:
        self._data: dict[str, Any] = {}

    def get(self, key: str, default: Any = None) -> Any:
        return deepcopy(self._data.get(key, default))

    def set(self, key: str, value: Any) -> None:
        self._data[key] = deepcopy(value)

    def contains(self, key: str) -> bool:
        return key in self._data

    def snapshot(self) -> dict[str, Any]:
        return deepcopy(self._data)

    def revert(self, snapshot: dict[str, Any]) -> None:
        self._data = deepcopy(snapshot)

    def as_dict(self) -> dict[str, Any]:
        return deepcopy(self._data)
