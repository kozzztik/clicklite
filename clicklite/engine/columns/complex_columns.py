import numpy as np

from clicklite.engine.columns.base import BaseColumnType, ColumnArgumentError, ColumnReadError
from clicklite.engine import NOT_SET
from clicklite.engine.columns import fixed_columns
from clicklite.engine.streams import BinaryMixins

END_OF_GRANULE_FLAG = 1 << 62
OFFSET_MASK = END_OF_GRANULE_FLAG - 1


class TupleColumn(BaseColumnType):
    def __init__(self, args: tuple = (), kwargs: dict = None):
        self.dtypes = []
        self.nested_columns = {}
        for i, arg in enumerate(args):
            if not isinstance(arg, BaseColumnType):
                raise ColumnArgumentError('All arguments of tuple must be column definitions')
            column_dtype = getattr(arg, 'dtype', None)
            if not column_dtype:
                raise ColumnArgumentError('To be a part of Tuple column, nested column should have dtype.')
            self.dtypes.append(column_dtype)
            self.nested_columns[str(i + 1)] = arg
        self.dtype = [(str(i), x) for i, x in enumerate(self.dtypes)]

    def read_n_items(self, streams: list[BinaryMixins|list], count: int, wide: bool) -> np.ndarray:
        if len(streams) != len(self.nested_columns):
            raise ColumnReadError('Expected read buffers for nested columns')

        structured = np.empty(count, dtype=self.dtype)
        for i, (stream, column) in enumerate(zip(streams, self.nested_columns.values())):
            if isinstance(stream, BinaryMixins):
                stream = [stream]
            structured[str(i)] = column.read_n_items(stream, count, wide)

        return structured

    def __bytes__(self):
        values_str = b', '.join(bytes(column) for column in self.nested_columns.values())
        return b'Tuple(' + values_str + b')'

    def write_n_items(self, streams: list[BinaryMixins | list], items: np.ndarray, wide: bool) -> None:
        if len(streams) != len(self.nested_columns):
            raise ColumnReadError('Expected read buffers for nested columns')
        for i, (stream, column_type) in enumerate(zip(streams, self.nested_columns.values())):
            if isinstance(stream, BinaryMixins):
                stream = [stream]
            column_type.write_n_items(stream, items[str(i)], wide)


class MapColumn(BaseColumnType):
    def __init__(self, args: tuple = (), kwargs: dict = None):
        if kwargs:
            raise ColumnArgumentError('Column not expects kwargs')
        if len(args) != 2:
            raise ColumnArgumentError('Column expects exactly 2 positional arguments')
        if not isinstance(args[0], BaseColumnType):
            raise ColumnArgumentError('Name argument should be a column definition')
        if not isinstance(args[1], BaseColumnType):
            raise ColumnArgumentError('Values argument should be a column definition')
        self.keys = args[0]
        self.values = args[1]
        self.sizes = fixed_columns.UInt64Column()
        self.nested_columns = {
            '.size0': self.sizes,
            'keys': self.keys,
            'values': self.values
        }

    def read_n_items(self, streams: list[BinaryMixins|list], count: int, wide: bool) -> np.ndarray:
        # TODO тут вероятно такой же поворот сюжета как с array
        sizes = self.sizes.read_n_items([streams[0]], count, wide)
        ends = np.cumsum(sizes)
        starts = ends - sizes
        keys_streams = [streams[1]] if isinstance(streams[1], BinaryMixins) else streams[1]
        keys_data = self.keys.read_n_items(keys_streams, ends[-1], wide)
        keys_data = np.frompyfunc(lambda s, e: keys_data[s:e], 2, 1)(starts, ends)

        values_streams = [streams[2]] if isinstance(streams[2], BinaryMixins) else streams[2]
        values_data = self.values.read_n_items(values_streams, ends[-1], wide)
        values_data = np.frompyfunc(lambda s, e: values_data[s:e], 2, 1)(starts, ends)
        return np.column_stack((keys_data, values_data))

    def write_n_items(self, streams: list[BinaryMixins | list], items: np.ndarray, wide: bool) -> None:
        raise NotImplementedError

    def __bytes__(self):
        return b'Map(' + bytes(self.keys) + b', ' + bytes(self.values) + b')'


class ArrayColumn(BaseColumnType):
    dtype = object

    def __init__(self, args: tuple = (), kwargs: dict = None):
        if kwargs:
            raise ColumnArgumentError('Column not expects kwargs')
        if len(args) != 1:
            raise ColumnArgumentError('Column expects exactly 1 positional arguments')
        if not isinstance(args[0], BaseColumnType):
            raise ColumnArgumentError('Argument should be a column definition')
        self.sizes = fixed_columns.UInt64Column()
        self.values: BaseColumnType = args[0]
        self.nested_columns = {
            '.size0': self.sizes,
            '': args[0],
        }

    def read_n_items(self, streams: list[BinaryMixins|list], count: int, wide: bool) -> np.ndarray:
        if len(streams) != 2:
            raise ColumnReadError('Expected 2 streams')
        if wide:
            sizes = self.sizes.read_n_items([streams[0]], count, wide)
            ends = np.cumsum(sizes)
        else:
            ends = self.sizes.read_n_items([streams[0]], count, wide)
            sizes = np.empty(count, dtype=self.sizes.dtype)
            sizes[0] = ends[0]
            sizes[1:] = ends[1:] - ends[:-1]
        starts = ends - sizes
        data_streams = [streams[1]] if isinstance(streams[1], BinaryMixins) else streams[1]
        data = self.values.read_n_items(data_streams, ends[-1], wide)
        make_view = np.frompyfunc(lambda s, e: data[s:e], 2, 1)
        return make_view(starts, ends)

    def write_n_items(self, streams: list[BinaryMixins | list], items: np.ndarray, wide: bool) -> None:
        if len(streams) != 2:
            raise ColumnReadError('Expected 2 streams')
        sizes = np.array([len(i) for i in items], dtype=self.sizes.dtype)
        if not wide:
            sizes = np.cumsum(sizes)
        self.sizes.write_n_items([streams[0]], sizes, wide)
        flat_items = np.concatenate(items)
        data_streams = [streams[1]] if isinstance(streams[1], BinaryMixins) else streams[1]
        self.values.write_n_items(data_streams, flat_items, wide)

    def __bytes__(self):
        return b'Array(' + bytes(self.values) + b')'


class LowCardinalityColumn(BaseColumnType):
    def __init__(self, args: tuple = (), kwargs: dict = None):
        if kwargs:
            raise ColumnArgumentError('Column not expects kwargs')
        if len(args) != 1:
            raise ColumnArgumentError('Column expects exactly 1 positional arguments')
        if not isinstance(args[0], BaseColumnType):
            raise ColumnArgumentError('Argument should be a column definition')
        self.dict = args[0]
        self.values = fixed_columns.UInt8Column() # на самом деле определяется динамически при чтении
        self.nested_columns = {
            '': self.values,
            '.dict': self.dict,
        }
        self.dtype = getattr(self.dict, 'dtype', None)

    def read_n_items(self, streams: list[BinaryMixins|list], count: int, wide: bool) -> np.ndarray:
        # TODO тут надо проверять что из какого потока идет

        if len(streams) != 2:
            raise ColumnReadError('Expected 2 streams')
        version = streams[0].read_uint64()
        if version != 1:
            raise Exception('Unknown low cardinality version')
        serialization_type = streams[0].read_uint64()

        # Lowest byte contains info about key type.
        key_type = serialization_type & 0xf
        # TODO есть еще управляющие флаги, и с ними надо разобраться
        keys_column = {
            0: fixed_columns.UInt8Column,
            1: fixed_columns.UInt16Column,
            2: fixed_columns.UInt32Column,
            3: fixed_columns.UInt64Column,
        }[key_type]()

        nullable = self.dict.nullable
        # Prevent null map reading. Reset nested column nullable flag.
        self.dict.nullable = False

        keys_count = streams[1].read_uint64()
        keys_streams = [streams[1]] if isinstance(streams[1], BinaryMixins) else streams[1]
        keys = self.dict.read_n_items(keys_streams, keys_count, wide)

        index_size = streams[0].read_uint64()
        index_streams = [streams[0]] if isinstance(streams[0], BinaryMixins) else streams[0]
        index = keys_column.read_n_items(index_streams, index_size, wide)

        if nullable:
            # тут надо подставить null как первое значение индекса.
            raise NotImplementedError

        return keys[index]

    def write_n_items(self, streams: list[BinaryMixins | list], items: np.ndarray, wide: bool) -> None:
        raise NotImplementedError

    def __bytes__(self):
        return b'LowCardinality(' + bytes(self.dict) + b')'


class SparseColumn(BaseColumnType):
    def __init__(self, args: tuple = (), kwargs: dict = None):
        if kwargs:
            raise ColumnArgumentError('Column not expects kwargs')
        if len(args) != 2:
            raise ColumnArgumentError('Column expects exactly 2 positional arguments')
        if not isinstance(args[0], BaseColumnType):
            raise ColumnArgumentError('Argument should be a column definition')
        self.values = args[0]
        if args[1] is NOT_SET:
            self.default_value = self.values.default_value
        else:
            self.default_value = args[1]
        self.nested_columns = {
            '': args[0],
            '.sparse.idx': fixed_columns.UInt64Column(),
        }

    def read_n_items(self, streams: list[BinaryMixins|list], count: int, wide: bool) -> np.ndarray:
        result = np.full(count, self.default_value, dtype=self.values.dtype)
        cursor = 0
        positions = []
        while cursor < count:
            value = streams[1].read_var_int()
            is_end_of_granule = bool(value & END_OF_GRANULE_FLAG)
            gap = value & OFFSET_MASK

            if is_end_of_granule:
                cursor += gap
            else:
                cursor += gap
                positions.append(cursor)
                cursor += 1

        non_default_count = len(positions)
        if non_default_count > 0:
            values_streams = [streams[0]] if isinstance(streams[0], BinaryMixins) else streams[0]
            values = self.values.read_n_items(values_streams, non_default_count, wide)
            result[positions] = values
        return result

    def write_n_items(self, streams: list[BinaryMixins | list], items: np.ndarray, wide: bool) -> None:
        raise NotImplementedError

    def __bytes__(self):
        return b'Sparse(' + bytes(self.values) + b')'
