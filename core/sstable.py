from dataclasses import dataclass
import json
from pathlib import Path
import struct
from typing import Iterator

from core.bloom import BloomFilter
from core.memtable import MemTableEntry


ENTRY_HEADER_FORMAT = ">dBII"
ENTRY_HEADER_SIZE = struct.calcsize(ENTRY_HEADER_FORMAT)
FOOTER_FORMAT = ">QQI4s"
FOOTER_SIZE = struct.calcsize(FOOTER_FORMAT)
MAGIC_BYTES = b"LTST"


@dataclass
class SSTableMetadata:
    file_path: Path
    entry_count: int
    file_size: int
    min_key: str
    max_key: str


class SSTableWriter:
    @staticmethod
    def write_from_entries(
        file_path: Path,
        entries: list[MemTableEntry],
        sparse_interval: int = 8,
    ) -> SSTableMetadata:
        bloom = BloomFilter(bit_size=max(256, len(entries) * 16), hash_count=4)
        sparse_index: list[tuple[str, int]] = []

        with open(file_path, "wb") as f:
            for idx, entry in enumerate(entries):
                offset = f.tell()
                if idx % max(1, sparse_interval) == 0:
                    sparse_index.append((entry.key, offset))

                bloom.add(entry.key)
                key_bytes = entry.key.encode("utf-8")
                val_bytes = entry.value.encode("utf-8")
                op_type = 1 if entry.is_delete else 0

                header = struct.pack(
                    ENTRY_HEADER_FORMAT,
                    entry.timestamp,
                    op_type,
                    len(key_bytes),
                    len(val_bytes),
                )
                f.write(header)
                f.write(key_bytes)
                f.write(val_bytes)

            index_offset = f.tell()
            index_bytes = json.dumps(sparse_index).encode("utf-8")
            f.write(index_bytes)

            bloom_offset = f.tell()
            f.write(bloom.to_bytes())

            footer = struct.pack(
                FOOTER_FORMAT,
                index_offset,
                bloom_offset,
                len(entries),
                MAGIC_BYTES,
            )
            f.write(footer)
            file_size = f.tell()

        return SSTableMetadata(
            file_path=file_path,
            entry_count=len(entries),
            file_size=file_size,
            min_key=entries[0].key if entries else "",
            max_key=entries[-1].key if entries else "",
        )


class SSTableReader:
    def __init__(self, file_path: Path):
        self.file_path = Path(file_path)
        self.index_offset = 0
        self.bloom_offset = 0
        self.entry_count = 0
        self.sparse_index: list[tuple[str, int]] = []
        self.bloom = BloomFilter(bit_size=256, hash_count=4)
        self._load_metadata()

    def _load_metadata(self) -> None:
        if not self.file_path.exists():
            return
        size = self.file_path.stat().st_size
        if size < FOOTER_SIZE:
            return

        with open(self.file_path, "rb") as f:
            f.seek(size - FOOTER_SIZE)
            footer_bytes = f.read(FOOTER_SIZE)
            index_offset, bloom_offset, entry_count, magic = struct.unpack(
                FOOTER_FORMAT, footer_bytes
            )
            if magic != MAGIC_BYTES:
                return

            self.index_offset = index_offset
            self.bloom_offset = bloom_offset
            self.entry_count = entry_count

            f.seek(self.index_offset)
            index_bytes = f.read(self.bloom_offset - self.index_offset)
            raw_index = json.loads(index_bytes.decode("utf-8"))
            self.sparse_index = [(item[0], int(item[1])) for item in raw_index]

            f.seek(self.bloom_offset)
            bloom_bytes = f.read((size - FOOTER_SIZE) - self.bloom_offset)
            self.bloom = BloomFilter.from_bytes(bloom_bytes, hash_count=4)

    def get(self, key: str) -> tuple[MemTableEntry | None, bool]:
        if not self.bloom.might_contain(key):
            return None, False

        start_offset = 0
        for idx_key, offset in self.sparse_index:
            if idx_key <= key:
                start_offset = offset
            else:
                break

        with open(self.file_path, "rb") as f:
            f.seek(start_offset)
            while f.tell() < self.index_offset:
                header_bytes = f.read(ENTRY_HEADER_SIZE)
                if len(header_bytes) < ENTRY_HEADER_SIZE:
                    break
                timestamp, op_type, key_len, val_len = struct.unpack(
                    ENTRY_HEADER_FORMAT, header_bytes
                )
                key_bytes = f.read(key_len)
                val_bytes = f.read(val_len)
                if len(key_bytes) < key_len or len(val_bytes) < val_len:
                    break
                current_key = key_bytes.decode("utf-8", errors="replace")
                if current_key == key:
                    return (
                        MemTableEntry(
                            key=current_key,
                            value=val_bytes.decode("utf-8", errors="replace"),
                            timestamp=timestamp,
                            is_delete=(op_type == 1),
                        ),
                        True,
                    )
                if current_key > key:
                    break

        return None, True

    def iter_entries(self) -> Iterator[MemTableEntry]:
        if not self.file_path.exists() or self.entry_count == 0:
            return

        with open(self.file_path, "rb") as f:
            f.seek(0)
            for _ in range(self.entry_count):
                if f.tell() >= self.index_offset:
                    break
                header_bytes = f.read(ENTRY_HEADER_SIZE)
                if len(header_bytes) < ENTRY_HEADER_SIZE:
                    break
                timestamp, op_type, key_len, val_len = struct.unpack(
                    ENTRY_HEADER_FORMAT, header_bytes
                )
                key_bytes = f.read(key_len)
                val_bytes = f.read(val_len)
                if len(key_bytes) < key_len or len(val_bytes) < val_len:
                    break
                yield MemTableEntry(
                    key=key_bytes.decode("utf-8", errors="replace"),
                    value=val_bytes.decode("utf-8", errors="replace"),
                    timestamp=timestamp,
                    is_delete=(op_type == 1),
                )
