from dataclasses import dataclass
from datetime import datetime
import os
from pathlib import Path
import struct
import zlib


HEADER_FORMAT = ">IdBII"
HEADER_SIZE = struct.calcsize(HEADER_FORMAT)
CHECKSUM_SIZE = 4


@dataclass
class WALRecord:
    timestamp: float
    op_type: int
    key: str
    value: str


class WriteAheadLog:
    def __init__(self, file_path: str | Path):
        self.file_path = Path(file_path)
        self.file_path.parent.mkdir(parents=True, exist_ok=True)
        if not self.file_path.exists():
            self.file_path.touch()

    def append(self, key: str, value: str = "", is_delete: bool = False) -> WALRecord:
        timestamp = datetime.now().astimezone().timestamp()
        op_type = 1 if is_delete else 0
        key_bytes = key.encode("utf-8")
        val_bytes = b"" if is_delete else value.encode("utf-8")

        header = struct.pack(
            HEADER_FORMAT,
            0,
            timestamp,
            op_type,
            len(key_bytes),
            len(val_bytes),
        )
        body = header[CHECKSUM_SIZE:] + key_bytes + val_bytes
        checksum = zlib.crc32(body) & 0xFFFFFFFF
        full_record = struct.pack(">I", checksum) + body

        with open(self.file_path, "ab") as f:
            f.write(full_record)
            f.flush()
            os.fsync(f.fileno())

        return WALRecord(
            timestamp=timestamp,
            op_type=op_type,
            key=key,
            value="" if is_delete else value,
        )

    def recover(self) -> list[WALRecord]:
        records: list[WALRecord] = []
        if not self.file_path.exists():
            return records

        with open(self.file_path, "rb") as f:
            while True:
                header_bytes = f.read(HEADER_SIZE)
                if len(header_bytes) < HEADER_SIZE:
                    break

                expected_crc, timestamp, op_type, key_len, val_len = struct.unpack(
                    HEADER_FORMAT, header_bytes
                )
                payload_len = key_len + val_len
                payload_bytes = f.read(payload_len)
                if len(payload_bytes) < payload_len:
                    break

                body = header_bytes[CHECKSUM_SIZE:] + payload_bytes
                actual_crc = zlib.crc32(body) & 0xFFFFFFFF
                if actual_crc != expected_crc:
                    break

                key = payload_bytes[:key_len].decode("utf-8")
                value = payload_bytes[key_len:].decode("utf-8")
                records.append(
                    WALRecord(
                        timestamp=timestamp,
                        op_type=op_type,
                        key=key,
                        value=value,
                    )
                )

        return records

    def clear(self) -> None:
        with open(self.file_path, "wb") as f:
            f.flush()
            os.fsync(f.fileno())
