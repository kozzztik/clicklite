import numpy as np

from clicklite.engine.columns.base import BaseColumnType, ColumnArgumentError, ColumnReadError
from clicklite.engine.streams import BytesStream


class StringColumn(BaseColumnType):
    dtype = np.dtype(np.bytes_)
    default_value = ''

    def __init__(self, args: tuple = (), kwargs: dict = None):
        if args:
            raise ColumnArgumentError('Column not expects args')
        if kwargs:
            raise ColumnArgumentError('Column not expects kwargs')

    def read_n_items(self, streams: list[BytesStream|list], count: int, wide: bool) -> np.ndarray:
        if len(streams) != 1:
            raise ColumnReadError('Expected exactly one stream')
        stream = streams[0]
        return np.array([stream.read_string() for _ in range(count)], dtype=bytes)

    def write_n_items(self, streams: list[BytesStream | list], items: np.ndarray, wide: bool) -> None:
        if len(streams) != 1:
            raise ColumnReadError('Expected exactly one stream')
        stream = streams[0]
        for item in items:
            stream.write_string(item)

    def __bytes__(self):
        return b'String'


class FixedStringColumn(BaseColumnType):
    size: int
    dtype = np.dtype(np.bytes_)  # TODO fixed size?

    def __init__(self, args: tuple = (), kwargs: dict = None):
        try:
            self.size = int(args[0])
        except ValueError:
            raise ColumnArgumentError('String length must be integer')
        except IndexError:
            raise ColumnArgumentError('String length required for FixedString')
        self.default_value = '\x00' * self.size

    def read_n_items(self, streams: list[BytesStream|list], count: int, wide: bool) -> np.ndarray:
        if len(streams) != 1:
            raise ColumnReadError('Expected exactly one stream')
        return np.array([streams[0].read(self.size) for _ in range(count)], dtype=f'|S{self.size}')

    def write_n_items(self, streams: list[BytesStream | list], items: np.ndarray, wide: bool) -> None:
        if len(streams) != 1:
            raise ColumnReadError('Expected exactly one stream')
        streams[0].write(bytes(items))

    def __bytes__(self):
        return f'FixedString({self.size})'.encode()


class UUIDColumn(FixedStringColumn):
    size = 16
    __init__ = StringColumn.__init__

    def __bytes__(self):
        return b'UUID'


class IPv6Column(UUIDColumn):
    def __bytes__(self):
        return b'IPv6'
