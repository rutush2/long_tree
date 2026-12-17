import hashlib


class BloomFilter:
    def __init__(self, bit_size: int = 256, hash_count: int = 4):
        self.bit_size = max(8, bit_size)
        self.hash_count = hash_count
        self.byte_array = bytearray((self.bit_size + 7) // 8)

    def _hashes(self, key: str) -> list[int]:
        positions = []
        raw = key.encode("utf-8")
        for seed in range(self.hash_count):
            digest = hashlib.sha256(seed.to_bytes(2, "big") + raw).digest()
            num = int.from_bytes(digest[:8], "big")
            positions.append(num % self.bit_size)
        return positions

    def add(self, key: str) -> None:
        for pos in self._hashes(key):
            self.byte_array[pos // 8] |= 1 << (pos % 8)

    def might_contain(self, key: str) -> bool:
        for pos in self._hashes(key):
            if not (self.byte_array[pos // 8] & (1 << (pos % 8))):
                return False
        return True

    def to_bytes(self) -> bytes:
        return bytes(self.byte_array)

    @classmethod
    def from_bytes(cls, data: bytes, hash_count: int = 4) -> "BloomFilter":
        bit_size = max(8, len(data) * 8)
        instance = cls(bit_size=bit_size, hash_count=hash_count)
        instance.byte_array = bytearray(data) if data else bytearray(1)
        return instance
