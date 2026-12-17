import numpy as np

from clicklite.engine.streams import BytesStream
from clicklite.engine.columns.base import FixedSizeColumnType, ColumnArgumentError


class Int8Column(FixedSizeColumnType):
    dtype = np.dtype(np.int8)
    default_value = 0

    def __bytes__(self):
        return b'Int8'


class UInt8Column(FixedSizeColumnType):
    dtype = np.dtype(np.uint8)
    default_value = 0

    def __bytes__(self):
        return b'UInt8'


class Int16Column(FixedSizeColumnType):
    dtype = np.dtype(np.int16)
    default_value = 0

    def __bytes__(self):
        return b'Int16'


class UInt16Column(FixedSizeColumnType):
    dtype = np.dtype(np.uint16)
    default_value = 0

    def __bytes__(self):
        return b'UInt16'


class Int32Column(FixedSizeColumnType):
    dtype = np.dtype(np.int32)
    default_value = 0

    def __bytes__(self):
        return b'Int32'


class UInt32Column(FixedSizeColumnType):
    dtype = np.dtype(np.uint32)
    default_value = 0

    def __bytes__(self):
        return b'UInt32'


class Int64Column(FixedSizeColumnType):
    dtype = np.dtype(np.int64)
    default_value = 0

    def __bytes__(self):
        return b'Int64'


class UInt64Column(FixedSizeColumnType):
    dtype = np.dtype(np.uint64)
    default_value = 0

    def __bytes__(self):
        return b'UInt64'

INT_COLUMNS = [
    Int8Column, UInt8Column, Int16Column, UInt16Column, Int32Column, UInt32Column, Int64Column, UInt64Column
]

class Float32Column(FixedSizeColumnType):
    dtype = np.dtype(np.float32)
    default_value = 0.0

    def __bytes__(self):
        return b'float32'


class Float64Column(FixedSizeColumnType):
    dtype = np.dtype(np.float64)
    default_value = 0.0

    def __bytes__(self):
        return b'float64'

FLOAT_COLUMNS = [
    Float32Column, Float64Column
]

class BoolColumn(FixedSizeColumnType):
    dtype = np.dtype(np.bool_)
    default_value = False

    def __bytes__(self):
        return b'bool'


class DateColumn(FixedSizeColumnType):
    dtype = np.dtype(np.uint16)
    as_dtype = 'datetime64[D]'
    default_value = np.datetime64(0, 'Y')

    def __bytes__(self):
        return b'Date'


class DateTimeColumn(DateColumn):
    dtype = np.dtype(np.uint32)
    as_dtype = 'datetime64[s]'
    default_value = np.datetime64(0, 'Y')

    timezone = ''

    def __init__(self, args: tuple = (), kwargs: dict = None):
        if args:
            self.timezone = str(args[0])
        if len(args) > 1:
            raise ColumnArgumentError("DateTime64 expects at most one argument")
        super().__init__((), kwargs)

    def __bytes__(self):
        return b'DateTime'


class DateTime64Column(FixedSizeColumnType):
    dtype = np.dtype(np.int64)
    as_dtype = None
    default_value = np.datetime64(0, 'Y')

    scale = 3
    max_scale = 9
    timezone = ''

    def __init__(self, args: tuple = (), kwargs: dict = None):
        if args:
            try:
                self.scale = int(args[0])
            except ValueError:
                raise ColumnArgumentError('DateTime64 scale must be integer number.')
            if len(args) > 1:
                self.timezone = str(args[1])
            if len(args) > 2:
                raise ColumnArgumentError("DateTime64 expects at most two arguments")
        super().__init__((), kwargs)

    def read_n_items(self, streams: list[BytesStream|list], count: int, wide: bool) -> np.ndarray:
        # Clickhouse:     t seconds is represented as t * 10^scale.
        # datetime64[ns]: t seconds is represented as t * 10^9.
        # Since 0 <= scale <= 9, multiply by the integer 10^(9 - scale).
        items = super().read_n_items(streams, count, wide)
        tmp = np.copy(items)
        tmp *= 10 ** (9 - self.scale)
        return tmp.view(dtype='datetime64[ns]')

    def write_n_items(self, streams: list[BytesStream | list], items: np.ndarray, wide: bool) -> None:
        raise NotImplementedError

    def __bytes__(self):
        if self.timezone:
            return f'DateTime64({self.scale}, "{self.timezone}")'.encode('ascii')
        else:
            return f'DateTime64({self.scale})'.encode('ascii')


DATE_COLUMNS = (DateColumn, DateTimeColumn, DateTime64Column)


class Enum8(FixedSizeColumnType):
    dtype = np.dtype(np.uint8)

    def __init__(self, args: tuple = (), kwargs: dict = None):
        self.values = kwargs
        self.default_value = list(self.values.values())[0] if self.values else None
        super().__init__(args, {})

    def __bytes__(self):
        values_str = ', '.join(f"'{k}' = {v}" for k, v in self.values.items())
        return f'Enum8({values_str})'.encode('ascii')


class Enum16(Enum8):
    dtype = np.dtype(np.uint16)

    def __bytes__(self):
        values_str = ', '.join(f"'{k}' = {v}" for k, v in self.values.items())
        return f'Enum16({values_str})'.encode('ascii')
