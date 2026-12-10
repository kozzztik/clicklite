import numpy as np

from clicklite.engine.columns.base import BaseColumnType, ColumnArgumentError, ColumnReadError
from clicklite.engine.streams import BytesStream


class StringColumn(BaseColumnType):
    dtype = np.dtype(np.str_)
    default_value = ''

    def __init__(self, args: tuple = (), kwargs: dict = None):
        if args:
            raise ColumnArgumentError('Column not expects args')
        if kwargs:
            raise ColumnArgumentError('Column not expects kwargs')

    def read_n_items(self, streams: list[BytesStream|list], count: int) -> np.ndarray:
        if len(streams) != 1:
            raise ColumnReadError('Expected exactly one stream')
        stream = streams[0]
        result = []
        for _ in range(count):
            size = stream.read_var_int()
            result.append(stream.read(size))
        return np.array(result, dtype=bytes)


class FixedStringColumn(BaseColumnType):
    size: int
    dtype = np.dtype(np.str_)  # TODO fixed size?

    def __init__(self, args: tuple = (), kwargs: dict = None):
        try:
            self.size = int(args[0])
        except ValueError:
            raise ColumnArgumentError('String length must be integer')
        except IndexError:
            raise ColumnArgumentError('String length required for FixedString')
        self.default_value = '\x00' * self.size

    def read_n_items(self, streams: list[BytesStream|list], count: int) -> np.ndarray:
        if len(streams) != 1:
            raise ColumnReadError('Expected exactly one stream')
        return np.array([streams[0].read(self.size) for _ in range(count)], dtype=f'|S{self.size}')


class UUIDColumn(FixedStringColumn):
    size = 16
    __init__ = StringColumn.__init__


class IPv6Column(UUIDColumn):
    pass
