from fastapi import FastAPI, HTTPException, Query

from api.schemas import (
    BatchPutRequest,
    CompactResponse,
    DeleteResponse,
    FlushResponse,
    GetResponse,
    PutRequest,
    PutResponse,
)
from core.store import LongTreeStore


app = FastAPI(title="LongTree Storage API", version="1.0.0")
store = LongTreeStore(data_dir="data", memtable_max_bytes=4096, sparse_interval=8, auto_compact_threshold=3)


@app.post("/kv", response_model=PutResponse)
def put_key(payload: PutRequest) -> PutResponse:
    result = store.put(key=payload.key, value=payload.value)
    return PutResponse(**result)


@app.post("/kv/batch", response_model=list[PutResponse])
def put_batch(payload: BatchPutRequest) -> list[PutResponse]:
    results = []
    for item in payload.items:
        res = store.put(key=item.key, value=item.value)
        results.append(PutResponse(**res))
    return results


@app.get("/kv/scan")
def scan_keys(prefix: str = Query(default="", description="Optional key prefix filter")) -> list[dict]:
    return store.scan(prefix=prefix)


@app.get("/kv/{key:path}", response_model=GetResponse)
def get_key(key: str) -> GetResponse:
    result = store.get(key=key)
    if not result["found"]:
        raise HTTPException(
            status_code=404,
            detail=f"Key '{key}' not found (lookup source: {result['source']})",
        )
    return GetResponse(**result)


@app.delete("/kv/{key:path}", response_model=DeleteResponse)
def delete_key(key: str) -> DeleteResponse:
    result = store.delete(key=key)
    return DeleteResponse(**result)


@app.post("/admin/flush", response_model=FlushResponse)
def flush_memtable() -> FlushResponse:
    result = store.flush()
    if result is None:
        return FlushResponse(flushed=False)
    return FlushResponse(flushed=True, **result)


@app.post("/admin/compact", response_model=CompactResponse)
def compact_sstables() -> CompactResponse:
    try:
        result = store.compact()
        return CompactResponse(**result)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Compaction failed: {exc}")


@app.get("/admin/status")
def get_status() -> dict:
    return store.status()


@app.get("/admin/keys")
def list_keys() -> list[str]:
    return store.list_all_keys()


@app.get("/admin/records")
def list_records() -> list[dict]:
    return store.list_all_records()
