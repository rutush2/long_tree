from datetime import datetime
import json
from pathlib import Path
import threading

from core.compactor import Compactor
from core.memtable import MemTable
from core.sstable import SSTableReader, SSTableWriter
from core.wal import WriteAheadLog


class LongTreeStore:
    def __init__(
        self,
        data_dir: str | Path = "data",
        memtable_max_bytes: int = 4096,
        sparse_interval: int = 8,
        auto_compact_threshold: int = 3,
    ):
        self.data_dir = Path(data_dir)
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.manifest_path = self.data_dir / "manifest.json"
        self.wal = WriteAheadLog(self.data_dir / "active.wal")
        self.memtable = MemTable(max_bytes=memtable_max_bytes)
        self.sparse_interval = sparse_interval
        self.auto_compact_threshold = auto_compact_threshold
        self._lock = threading.RLock()

        self.sstable_files: list[str] = []
        self.readers: list[SSTableReader] = []
        self.last_compaction_event: dict | None = None
        self.stats = {
            "puts": 0,
            "deletes": 0,
            "gets": 0,
            "scans": 0,
            "memtable_hits": 0,
            "sstable_hits": 0,
            "bloom_skips": 0,
            "bloom_checks": 0,
            "flushes": 0,
            "compactions": 0,
        }

        self._load_manifest()
        self._recover_from_wal()

    def _load_manifest(self) -> None:
        if self.manifest_path.exists():
            raw = json.loads(self.manifest_path.read_text(encoding="utf-8"))
            self.sstable_files = [
                name for name in raw.get("sstables", []) if (self.data_dir / name).exists()
            ]
        else:
            self.sstable_files = []
            self._save_manifest()

        self.readers = [SSTableReader(self.data_dir / name) for name in self.sstable_files]

    def _save_manifest(self) -> None:
        payload = {
            "updated_at": datetime.now().astimezone().isoformat(),
            "sstables": self.sstable_files,
        }
        self.manifest_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")

    def _recover_from_wal(self) -> None:
        records = self.wal.recover()
        for record in records:
            if record.op_type == 1:
                self.memtable.delete(record.key, timestamp=record.timestamp)
            else:
                self.memtable.put(record.key, record.value, timestamp=record.timestamp)

    def _flush_memtable_only(self) -> dict | None:
        entries = self.memtable.sorted_entries()
        if not entries:
            return None

        stamp = datetime.now().astimezone().strftime("%Y%m%d_%H%M%S_%f")
        filename = f"sst_{stamp}.sst"
        file_path = self.data_dir / filename

        meta = SSTableWriter.write_from_entries(
            file_path=file_path,
            entries=entries,
            sparse_interval=self.sparse_interval,
        )

        self.sstable_files.insert(0, filename)
        self.readers.insert(0, SSTableReader(file_path))
        self._save_manifest()
        self.memtable.clear()
        self.wal.clear()
        self.stats["flushes"] += 1

        return {
            "file": filename,
            "entry_count": meta.entry_count,
            "file_size": meta.file_size,
            "min_key": meta.min_key,
            "max_key": meta.max_key,
        }

    def put(self, key: str, value: str) -> dict:
        with self._lock:
            record = self.wal.append(key=key, value=value, is_delete=False)
            self.memtable.put(key=key, value=value, timestamp=record.timestamp)
            self.stats["puts"] += 1

            flushed = False
            if self.memtable.is_full():
                self.flush()
                flushed = True

            return {
                "key": key,
                "value": value,
                "timestamp": record.timestamp,
                "flushed": flushed,
            }

    def delete(self, key: str) -> dict:
        with self._lock:
            record = self.wal.append(key=key, is_delete=True)
            self.memtable.delete(key=key, timestamp=record.timestamp)
            self.stats["deletes"] += 1

            flushed = False
            if self.memtable.is_full():
                self.flush()
                flushed = True

            return {
                "key": key,
                "deleted": True,
                "timestamp": record.timestamp,
                "flushed": flushed,
            }

    def get(self, key: str) -> dict:
        with self._lock:
            self.stats["gets"] += 1
            mem_entry = self.memtable.get(key)
            if mem_entry is not None:
                self.stats["memtable_hits"] += 1
                if mem_entry.is_delete:
                    return {"key": key, "found": False, "value": None, "source": "memtable_tombstone"}
                return {"key": key, "found": True, "value": mem_entry.value, "source": "memtable"}

            for idx, reader in enumerate(self.readers):
                self.stats["bloom_checks"] += 1
                entry, bloom_passed = reader.get(key)
                if not bloom_passed:
                    self.stats["bloom_skips"] += 1
                    continue
                if entry is not None:
                    self.stats["sstable_hits"] += 1
                    source_name = self.sstable_files[idx]
                    if entry.is_delete:
                        return {"key": key, "found": False, "value": None, "source": f"{source_name}:tombstone"}
                    return {"key": key, "found": True, "value": entry.value, "source": source_name}

            return {"key": key, "found": False, "value": None, "source": "none"}

    def scan(self, prefix: str = "") -> list[dict]:
        with self._lock:
            self.stats["scans"] += 1
            latest_by_key: dict[str, dict] = {}
            for idx, reader in enumerate(reversed(self.readers)):
                filename = self.sstable_files[len(self.sstable_files) - 1 - idx]
                for entry in reader.iter_entries():
                    if prefix and not entry.key.startswith(prefix):
                        continue
                    existing = latest_by_key.get(entry.key)
                    if existing is None or entry.timestamp >= existing["timestamp"]:
                        latest_by_key[entry.key] = {
                            "key": entry.key,
                            "value": entry.value,
                            "is_delete": entry.is_delete,
                            "timestamp": entry.timestamp,
                            "location": filename,
                        }

            for entry in self.memtable.sorted_entries():
                if prefix and not entry.key.startswith(prefix):
                    continue
                existing = latest_by_key.get(entry.key)
                if existing is None or entry.timestamp >= existing["timestamp"]:
                    latest_by_key[entry.key] = {
                        "key": entry.key,
                        "value": entry.value,
                        "is_delete": entry.is_delete,
                        "timestamp": entry.timestamp,
                        "location": "memtable (RAM)",
                    }

            return [
                {
                    "key": latest_by_key[k]["key"],
                    "value": latest_by_key[k]["value"],
                    "location": latest_by_key[k]["location"],
                    "timestamp": latest_by_key[k]["timestamp"],
                }
                for k in sorted(latest_by_key.keys())
                if not latest_by_key[k]["is_delete"]
            ]

    def flush(self) -> dict | None:
        with self._lock:
            flush_result = self._flush_memtable_only()
            if flush_result is None:
                return None

            auto_compacted = None
            if len(self.sstable_files) >= self.auto_compact_threshold:
                auto_compacted = self.compact()

            flush_result["auto_compacted"] = auto_compacted
            return flush_result

    def compact(self) -> dict:
        with self._lock:
            if self.memtable.count() > 0:
                self._flush_memtable_only()

            if len(self.sstable_files) == 0:
                return {"compacted": False, "reason": "No SSTables or MemTable entries to compact"}

            old_paths = [self.data_dir / name for name in self.sstable_files]
            stamp = datetime.now().astimezone().strftime("%Y%m%d_%H%M%S_%f")
            new_filename = f"sst_compacted_{stamp}.sst"
            new_path = self.data_dir / new_filename

            meta = Compactor.compact_sstables(
                sstable_paths=old_paths,
                output_path=new_path,
                sparse_interval=self.sparse_interval,
            )

            if meta is None:
                self.sstable_files = []
                self.readers = []
            else:
                self.sstable_files = [new_filename]
                self.readers = [SSTableReader(new_path)]

            self._save_manifest()
            self.stats["compactions"] += 1
            self.last_compaction_event = {
                "timestamp": datetime.now().astimezone().strftime("%H:%M:%S"),
                "merged_files": len(old_paths),
                "output_file": new_filename if meta else None,
                "live_entries": meta.entry_count if meta else 0,
            }

            return {
                "compacted": True,
                "output_file": new_filename if meta else None,
                "entry_count": meta.entry_count if meta else 0,
                "file_size": meta.file_size if meta else 0,
            }


    def status(self) -> dict:
        with self._lock:
            wal_size = self.wal.file_path.stat().st_size if self.wal.file_path.exists() else 0
            sstable_details = []
            for name in self.sstable_files:
                path = self.data_dir / name
                if path.exists():
                    sstable_details.append(
                        {
                            "file": name,
                            "size_bytes": path.stat().st_size,
                        }
                    )

            return {
                "memtable_entries": self.memtable.count(),
                "memtable_bytes": self.memtable.byte_size,
                "memtable_max_bytes": self.memtable.max_bytes,
                "auto_compact_threshold": self.auto_compact_threshold,
                "last_compaction": self.last_compaction_event,
                "wal_bytes": wal_size,
                "sstable_count": len(sstable_details),
                "sstables": sstable_details,
                "stats": dict(self.stats),
                "memtable_preview": [
                    {
                        "key": e.key,
                        "value": e.value,
                        "is_delete": e.is_delete,
                        "timestamp": e.timestamp,
                    }
                    for e in self.memtable.sorted_entries()
                ],
            }

    def list_all_keys(self) -> list[str]:
        with self._lock:
            latest_by_key: dict[str, tuple[float, bool]] = {}
            for reader in reversed(self.readers):
                for entry in reader.iter_entries():
                    existing = latest_by_key.get(entry.key)
                    if existing is None or entry.timestamp >= existing[0]:
                        latest_by_key[entry.key] = (entry.timestamp, entry.is_delete)

            for entry in self.memtable.sorted_entries():
                existing = latest_by_key.get(entry.key)
                if existing is None or entry.timestamp >= existing[0]:
                    latest_by_key[entry.key] = (entry.timestamp, entry.is_delete)

            return sorted(k for k, (_, is_del) in latest_by_key.items() if not is_del)

    def list_all_records(self) -> list[dict]:
        return self.scan(prefix="")
