import abc

import numpy as np

from clicklite.engine.streams import BytesStream


class BaseColumnType(abc.ABC):
    nested_columns: dict[str, "BaseColumnType"] | None = None
    nullable = False

    @abc.abstractmethod
    def __init__(self, args: tuple = (), kwargs: dict = None):
        raise NotImplementedError

    @abc.abstractmethod
    def read_n_items(self, streams: list[BytesStream|list], count: int) -> np.ndarray:
        raise NotImplementedError

    def __repr__(self):
        return f'{self.__class__.__name__}'

    def build_streams_tree(self, name: str) -> tuple[list[list|None], list[tuple[str, list, int]]]:
        tree = []
        leafs = []
        nested_columns = self.nested_columns if self.nested_columns is not None else {'': self}
        for suffix, nested_column_type in nested_columns.items():
            nested_name = '.'.join((name, suffix)) if suffix and not suffix.startswith('.') else name + suffix
            if nested_column_type.nested_columns is None:
                leafs.append((nested_name, tree, len(tree)))
                tree.append(None)
            else:
                nested_tree, nested_leafs = nested_column_type.build_streams_tree(nested_name)
                leafs.extend(nested_leafs)
                tree.append(nested_tree)
        return tree, leafs


class FixedSizeColumnType(BaseColumnType):
    dtype: np.dtype
    as_dtype: str = None

    def __init__(self, args: tuple = (), kwargs: dict = None):
        if args:
            raise ColumnArgumentError('Column not expects args')
        if kwargs:
            raise ColumnArgumentError('Column not expects kwargs')

    def read_n_items(self, streams: list[BytesStream|list], count: int) -> np.ndarray:
        if len(streams) != 1:
            raise ColumnReadError('Expected exactly one read buffer')
        buffer = streams[0].read(self.dtype.itemsize * count)
        result = np.frombuffer(buffer, self.dtype.newbyteorder('<'))
        if self.as_dtype:
            result = result.astype(dtype=self.as_dtype)
        return result


class ColumnArgumentError(Exception):
    pass


class ColumnReadError(Exception):
    pass