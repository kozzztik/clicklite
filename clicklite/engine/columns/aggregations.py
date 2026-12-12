import io

import numpy as np

from clicklite.engine.columns.base import BaseColumnType, ColumnArgumentError


class SimpleAggregateColumn(BaseColumnType):
    def __init__(self, args: tuple = (), kwargs: dict = None):
        if kwargs:
            raise ColumnArgumentError('Column not expects kwargs')
        if len(args) != 2:
            raise ColumnArgumentError('Column expects exactly 2 args')
        # TODO check first argument
        if not isinstance(args[1], BaseColumnType):
            raise ColumnArgumentError('Second argument should be column type')
        self.values = args[1]
        self.dtype = getattr(self.values, 'dtype', None)

    def read_n_items(self, stream: io.BytesIO, count: int) -> np.ndarray:
        raise self.values.read_n_items(stream, count)

    def __bytes__(self):
        return b'SimpleAggregateFunction()' # TODO


class AggregateFunctionColumn(BaseColumnType):
    def __init__(self, args: tuple = (), kwargs: dict = None):
        if kwargs:
            raise ColumnArgumentError('Column not expects kwargs')
        if len(args) != 2:
            raise ColumnArgumentError('Column expects exactly 2 args')

    def read_n_items(self, stream: io.BytesIO, count: int) -> np.ndarray:
        raise NotImplementedError

    def __bytes__(self):
        return b'AggregateFunction()' # TODO
