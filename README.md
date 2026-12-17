
```markdown
# LongTree (`long_tree`)

A Log-Structured Merge-Tree (LSM-Tree) key-value storage system implemented in Python with a FastAPI REST interface and a live Streamlit inspection dashboard.

## Architecture

- **`core/bloom.py`**: Bit-array Bloom filter using SHA-256 seeded hashes to skip unnecessary disk reads for missing keys.
- **`core/wal.py`**: Append-only binary Write-Ahead Log (`active.wal`) with CRC32 checksums for crash recovery.
- **`core/memtable.py`**: Sorted in-memory staging buffer tracking byte size, updates, and delete tombstones.
- **`core/sstable.py`**: Immutable binary Sorted String Table (`.sst`) writer and reader featuring sparse key offsets, embedded Bloom filters, and an `LTST` metadata footer.
- **`core/compactor.py`**: Multi-segment SSTable merger that resolves duplicate keys by timestamp and purges deleted tombstones.
- **`core/store.py`**: Thread-safe storage coordinator managing WAL recovery, automatic MemTable flushes, automatic compaction at 3 SSTables, prefix scans, and unified record listings.
- **`api/schemas.py` & `api/main.py`**: FastAPI endpoints for single/batch writes, point reads, prefix scans, deletes, flushes, compaction, and live metrics.
- **`ui/dashboard.py`**: Interactive Streamlit control panel with 2-second live synchronization, active record filtering, storage footprint charts, and MemTable/SSTable inspection tables.

## Project Structure

```text
long_tree/
├── api/
│   ├── main.py
│   └── schemas.py
├── core/
│   ├── bloom.py
│   ├── compactor.py
│   ├── memtable.py
│   ├── sstable.py
│   ├── store.py
│   └── wal.py
├── ui/
│   └── dashboard.py
├── .gitignore
├── README.md
└── requirements.txt
```

## Local Setup

1. Create and activate a virtual environment:
   ```bash
   python -m venv .venv
   .venv\Scripts\activate
   ```

2. Install dependencies:
   ```bash
   pip install -r requirements.txt
   ```

3. Start the FastAPI backend:
   ```bash
   uvicorn api.main:app
   ```

4. In a second terminal, launch the Streamlit dashboard:
   ```bash
   streamlit run ui/dashboard.py
   ```

## API Endpoints

- `POST /kv` - Insert or update a key-value pair
- `POST /kv/batch` - Insert multiple records in a single batch
- `GET /kv/scan?prefix=...` - Scan live records matching an optional key prefix across RAM and disk
- `GET /kv/{key}` - Read a single key by key name
- `DELETE /kv/{key}` - Write a delete tombstone for a key
- `POST /admin/flush` - Flush the current MemTable to an immutable `.sst` file
- `POST /admin/compact` - Flush pending MemTable entries and merge SSTables into a single compacted segment
- `GET /admin/status` - Retrieve storage metrics, buffer fill state, and SSTable metadata
- `GET /admin/keys` - List all active keys
- `GET /admin/records` - List all active records with their current storage location
```

