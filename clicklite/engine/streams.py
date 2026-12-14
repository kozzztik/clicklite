import abc
import io
from abc import abstractmethod
from struct import Struct, pack
import ctypes

import numpy as np
from lz4 import block as lz4_block
import zstd
from clickhouse_cityhash.cityhash import CityHash128

METHOD_LZ4 = 0x82
METHOD_ZSTD = 0x90
METHOD_MULTIPLE = 0x91
METHOD_DELTA = 0x92

def delta_codec_decode(buffer: bytes, _: int):
    if len(buffer) < 2:
        raise ValueError("Missing Delta header")
    bytes_size = buffer[0]

    if bytes_size not in (1, 2, 4, 8):
        raise ValueError(f"Unsupported Delta byte width: {bytes_size}")
    dtype = np.dtype(f"<u{bytes_size}")
    return np.cumsum(
        np.frombuffer(
            buffer[2:len(buffer) - buffer[1]],
            dtype=dtype
        ),
        dtype=dtype
    ).tobytes()

def multiple_decode(data: bytes, size: int) -> bytes:
    stream = BytesStream(data)
    codec_length = stream.read_uint8()
    methods = []
    for _ in range(codec_length):
        method_id = stream.read_uint8()
        method = decompression_methods.get(method_id)
        if method is None:
            raise NotImplementedError("Decompression method is not supported")
        methods.append((method_id, method))
    if not methods:
        raise ValueError('No methods found in multiple codec')
    while methods:
        method_id, method = methods.pop()
        header = CompressionHeader.from_buffer_copy(stream.read(header_size))
        if header.method != method_id:
            raise ValueError("Method id in subheader not matched main header")
        result = method(stream.read(), header.uncompressed_size)
        if methods:
            stream = BytesStream(result)
    return result


decompression_methods = {
    METHOD_LZ4: lambda data, size: lz4_block.decompress(data, uncompressed_size=size),
    METHOD_ZSTD: lambda data, size: zstd.decompress(data),
    METHOD_MULTIPLE: multiple_decode,
    METHOD_DELTA: delta_codec_decode,
}

compression_methods = {
    METHOD_LZ4: lambda data: lz4_block.compress(data, store_size=False, mode='default'),
    METHOD_ZSTD: lambda data: zstd.compress(data),
    # TODO: delta
}

MAX_UINT64 = (1 << 64) - 1
MAX_INT64 = (1 << 63) - 1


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

    def read_int32(self):
        return self.read_int('i')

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

    def read_string(self) -> bytes:
        size = self.read_var_int()
        return self.read(size)

    def write_int(self, fmt: str, number: int) -> None:
        self.write(pack('<' + fmt, number))

    def write_uint8(self, number: int) -> None:
        self.write_int('B', number)

    def write_uint32(self, number: int) -> None:
        self.write_int('I', number)

    def write_int32(self, number: int) -> None:
        self.write_int('i', number)

    def write_uint64(self, number: int) -> None:
        self.write_int('Q', number)

    def write_uint128(self, number: int) -> None:
        self.write(pack('<QQ', (number >> 64) & MAX_UINT64, number & MAX_UINT64))

    def write_var_int(self, number: int) -> None:
        while True:
            to_write = number & 0x7f
            number >>= 7
            if number:
                self.write(bytes([to_write | 0x80]))
            else:
                self.write(bytes([to_write]))
                break
    def write_string(self, data: bytes) -> None:
        self.write_var_int(len(data))
        self.write(data)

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

    def write_compressed(self, method_id, data: bytes):
        method = compression_methods.get(method_id)
        compressed = method(data)
        header = CompressionHeader(
            method=method_id,
            compressed_size=len(compressed) + header_size,
            uncompressed_size=len(data)
        )
        headered_data = bytes(header) + compressed
        self.write(CityHash128(headered_data))
        self.write(headered_data)

    @abstractmethod
    def eof(self) -> bool:
        raise NotImplementedError


class BytesStream(BinaryMixins, io.BytesIO):
    def __init__(self, buffer: bytes = b''):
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


class CompressedStreamReader(io.RawIOBase, BinaryMixins):
    def __init__(self, raw_stream: BinaryMixins):
        self.raw_stream = raw_stream
        self.buffer = b''
        self.pos = 0
        self.raw_pos = 0
        super().__init__()

    def read(self, size=-1):
        if not size:
            return b''
        if size < 0 and self.pos < len(self.buffer):
            self.pos = len(self.buffer)
            return self.buffer[self.pos:]
        result = self.buffer[self.pos:self.pos + size]
        self.pos += len(result)
        rest = size - len(result)
        while not result or rest > 0:
            self.raw_pos = self.raw_stream.tell()
            self.buffer = self.raw_stream.read_decompressed()
            if size < 0:
                rest = len(self.buffer)
            self.pos = min(rest, len(self.buffer))
            result += self.buffer[:rest]
            rest -= self.pos
        return result

    def tell(self):
        return self.pos

    def seek(self, pos, whence = 0, /):
        self.pos = pos  # TODO надо учитывать whence

    def seek_raw(self, pos):
        if pos == self.raw_pos:
            self.pos = 0
        else:
            self.pos = 0
            self.raw_stream.seek(pos)
            self.buffer = self.raw_stream.read_decompressed()
            self.raw_pos = pos

    def eof(self):
        return self.pos >= len(self.buffer) and self.raw_stream.eof()

    def flush(self):
        pass


class CompressedStreamWriter(BinaryMixins):
    def __init__(self, raw_stream: BinaryMixins, method_id: int, buffer_limit=1024 * 1024):
        self.raw_steam = raw_stream
        self.method_id = method_id
        self.buffer_limit = buffer_limit
        super().__init__()

    def _send_data(self, buffer: bytes) -> bytes:
        while len(buffer) > self.buffer_limit:
            to_send, buffer = buffer[:self.buffer_limit], buffer[self.buffer_limit:]
            self.raw_steam.write_compressed(self.method_id, to_send)
        return buffer

    def write(self, buffer: bytes):
        self.raw_steam.write(buffer)
        if self.raw_steam.tell() >= self.buffer_limit:
            buffer = self.getvalue()
            while len(buffer) > self.buffer_limit:
                to_send, buffer = buffer[:self.buffer_limit], buffer[self.buffer_limit:]
                self.raw_steam.write_compressed(self.method_id, to_send)
            self.truncate()
            # TODO check pos
            self.write(buffer)

    def flush(self):
        buffer = self.getvalue()
        while buffer:
            to_send, buffer = buffer[:self.buffer_limit], buffer[self.buffer_limit:]
            self.raw_steam.write_compressed(self.method_id, to_send)
        self.truncate()

    def eof(self) -> bool:
        return self.raw_steam.eof()
