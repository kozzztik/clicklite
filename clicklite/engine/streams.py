import abc
import io
from abc import abstractmethod

from struct import Struct
import ctypes

from lz4 import block as lz4_block
import zstd
from clickhouse_cityhash.cityhash import CityHash128

decompression_methods = {
    0x82: lambda data, size: lz4_block.decompress(data, uncompressed_size=size),
    0x90: lambda data, size: zstd.decompress(data)
}


class CompressionHeader(ctypes.LittleEndianStructure):
    _pack_ = 1
    _fields_ = (
        ('method', ctypes.c_uint8),
        ('compressed_size', ctypes.c_uint32),
        ('uncompressed_size', ctypes.c_uint32),
    )
header_size = ctypes.sizeof(CompressionHeader)


class BinaryMixins(io.BytesIO, abc.ABC):
    def read_int(self, fmt: str) -> int:
        """
        Reads int from buffer with provided format.
        """
        # Little endian.
        s = Struct('<' + fmt)
        return s.unpack(self.read(s.size))[0]

    def read_uint8(self) -> int:
        return self.read_int('B')

    def read_uint32(self):
        return self.read_int('I')

    def read_uint64(self) -> int:
        return self.read_int('Q')

    def read_uint128(self) -> int:
        hi = self.read_int('Q')
        lo = self.read_int('Q')
        return (hi << 64) + lo

    def read_var_int(self) -> int:
        result = shift = 0
        while True:
            i = self.read_uint8()
            result += (i & 0x7f) << shift
            shift += 7
            if i < 0x80:
                break
        return result

    def read_decompressed(self) -> bytes:
        if self.eof():
            return b''

        compressed_hash = self.read_uint128()
        header_data = self.read(header_size)
        header = CompressionHeader.from_buffer_copy(header_data)
        method = decompression_methods.get(header.method)
        if method is None:
            raise NotImplementedError("Decompression method is not supported")

        compressed = self.read(header.compressed_size - header_size)

        if CityHash128(header_data + compressed) != compressed_hash:
            raise Exception("Checksum mismatch")

        return method(compressed, header.uncompressed_size)

    @abstractmethod
    def eof(self) -> bool:
        raise NotImplementedError


class BytesStream(BinaryMixins, io.BytesIO):
    def __init__(self, buffer: bytes):
        self.size = len(buffer)
        super().__init__(buffer)

    def eof(self) -> bool:
        return self.tell() >= self.size


class FileStream(io.RawIOBase, BinaryMixins):
    def __init__(self, f: io.BufferedReader):
        self.f = f
        old_pos = f.tell()
        f.seek(0, 2)
        self.size = f.tell()
        f.seek(old_pos)
        super().__init__()

    def read(self, size=-1, /) -> bytes:
        return self.f.read(size)

    def eof(self) -> bool:
        return self.f.tell() >= self.size

    def tell(self):
        return self.f.tell()

    def seek(self, pos, whence = 0, /):
        self.f.seek(pos, whence)
