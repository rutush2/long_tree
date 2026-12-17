from pathlib import Path

from core.memtable import MemTableEntry
from core.sstable import SSTableMetadata, SSTableReader, SSTableWriter


class Compactor:
    @staticmethod
    def compact_sstables(
            sstable_paths: list[Path],
            output_path: Path,
            sparse_interval: int = 8,

    ) -> SSTableMetadata | None:
        latest_by_key: dict[str, MemtableEntry] = {}

        for path in sstable_paths:
            if not path.exists():
                continue
            reader = SSTableReader(path)
            for entry in reader.iter_entries():
                existing = latest_by_key.get(entry.key)
                if existing is None or entry.timestamp > existing.timestamp:
                    latest_by_key[entry.key] = entry

            live_entries = [
                latest_by_key[k]
                for k in sorted(latest_by_key.keys())
                if not latest_by_key[k].is_delete
            ]

            if not live_entries:
                for path in sstable_paths:
                    if path.exists():
                        path.unlink()
                return None

            metadata = SSTableWriter.write_from_entries(
                file_path=output_path,
                entries=live_entries,
                sparse_interval=sparse_interval,
            )

            for path in sstable_paths:
                if path.exists() and path.resolve() != output_path.resolve():
                    path.unlink()

            return metadata