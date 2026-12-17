from dataclasses import dataclass
from datetime import datetime


@dataclass
class MemTableEntry:
    key: str
    value: str
    timestamp: float
    is_delete: bool = False


class MemTable:
    def __init__(self, max_bytes: int = 4096):
        self.max_bytes = max_bytes
        self._entries: dict[str, MemTableEntry] = {}
        self.byte_size: int = 0

    def _entry_bytes(self, key: str, value: str) -> int:
        return len(key.encode("utf-8")) + len(value.encode("utf-8")) + 9

    def put(self, key: str, value: str, timestamp: float | None = None) -> MemTableEntry:
        ts = timestamp if timestamp is not None else datetime.now().astimezone().timestamp()
        if key in self._entries:
            old = self._entries[key]
            self.byte_size -= self._entry_bytes(old.key, old.value)

        entry = MemTableEntry(key=key, value=value, timestamp=ts, is_delete=False)
        self._entries[key] = entry
        self.byte_size += self._entry_bytes(key, value)
        return entry

    def delete(self, key: str, timestamp: float | None = None) -> MemTableEntry:
        ts = timestamp if timestamp is not None else datetime.now().astimezone().timestamp()
        if key in self._entries:
            old = self._entries[key]
            self.byte_size -= self._entry_bytes(old.key, old.value)

        entry = MemTableEntry(key=key, value="", timestamp=ts, is_delete=True)
        self._entries[key] = entry
        self.byte_size += self._entry_bytes(key, "")
        return entry

    def get(self, key: str) -> MemTableEntry | None:
        return self._entries.get(key)

    def is_full(self) -> bool:
        return self.byte_size >= self.max_bytes

    def sorted_entries(self) -> list[MemTableEntry]:
        return [self._entries[k] for k in sorted(self._entries.keys())]

    def count(self) -> int:
        return len(self._entries)

    def clear(self) -> None:
        self._entries.clear()
        self.byte_size = 0
