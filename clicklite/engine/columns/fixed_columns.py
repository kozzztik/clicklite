import numpy as np

from clicklite.engine.streams import BytesStream
from clicklite.engine.columns.base import FixedSizeColumnType, ColumnArgumentError


class Int8Column(FixedSizeColumnType):
    dtype = np.dtype(np.int8)
    default_value = 0

class UInt8Column(FixedSizeColumnType):
    dtype = np.dtype(np.uint8)
    default_value = 0

class Int16Column(FixedSizeColumnType):
    dtype = np.dtype(np.int16)
    default_value = 0

class UInt16Column(FixedSizeColumnType):
    dtype = np.dtype(np.uint16)
    default_value = 0

class Int32Column(FixedSizeColumnType):
    dtype = np.dtype(np.int32)
    default_value = 0

class UInt32Column(FixedSizeColumnType):
    dtype = np.dtype(np.uint32)
    default_value = 0

class Int64Column(FixedSizeColumnType):
    dtype = np.dtype(np.int64)
    default_value = 0

class UInt64Column(FixedSizeColumnType):
    dtype = np.dtype(np.uint64)
    default_value = 0

class Float32Column(FixedSizeColumnType):
    dtype = np.dtype(np.float32)
    default_value = 0.0

class Float64Column(FixedSizeColumnType):
    dtype = np.dtype(np.float64)
    default_value = 0.0

class BoolColumn(FixedSizeColumnType):
    dtype = np.dtype(np.bool_)
    default_value = False

class DateColumn(FixedSizeColumnType):
    dtype = np.dtype(np.uint16)
    as_dtype = 'datetime64[D]'
    default_value = np.datetime64(0, 'Y')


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

    def read_n_items(self, streams: list[BytesStream|list], count: int) -> np.ndarray:
        # Clickhouse:     t seconds is represented as t * 10^scale.
        # datetime64[ns]: t seconds is represented as t * 10^9.
        # Since 0 <= scale <= 9, multiply by the integer 10^(9 - scale).
        items = super().read_n_items(streams, count)
        tmp = np.copy(items)
        tmp *= 10 ** (9 - self.scale)
        return tmp.view(dtype='datetime64[ns]')


DATE_COLUMNS = (DateColumn, DateTimeColumn, DateTime64Column)


class Enum8(FixedSizeColumnType):
    dtype = np.dtype(np.uint8)

    def __init__(self, args: tuple = (), kwargs: dict = None):
        self.values = kwargs
        self.default_value = list(self.values.values())[0] if self.values else None
        super().__init__(args, {})


class Enum16(Enum8):
    dtype = np.dtype(np.uint16)
