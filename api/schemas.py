from pydantic import BaseModel, Field


class PutRequest(BaseModel):
    key: str = Field(min_length=1, examples=["session:usr_8412"])
    value: str = Field(examples=["role=admin;region=eu-central"])


class BatchPutRequest(BaseModel):
    items: list[PutRequest] = Field(min_length=1)


class PutResponse(BaseModel):
    key: str
    value: str
    timestamp: float
    flushed: bool


class GetResponse(BaseModel):
    key: str
    found: bool
    value: str | None
    source: str


class DeleteResponse(BaseModel):
    key: str
    deleted: bool
    timestamp: float
    flushed: bool


class FlushResponse(BaseModel):
    flushed: bool
    file: str | None = None
    entry_count: int = 0
    file_size: int = 0
    min_key: str | None = None
    max_key: str | None = None


class CompactResponse(BaseModel):
    compacted: bool
    reason: str | None = None
    output_file: str | None = None
    entry_count: int = 0
    file_size: int = 0
