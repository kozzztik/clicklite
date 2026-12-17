import typing as t

import numpy as np

from clicklite.engine.base import BaseTable, DataBlock, DEFAULT_BLOCK_SIZE


class InMemoryTable(BaseTable):
    def __init__(self, name: str):
        super().__init__(name)
        self.storage: dict[str, np.ndarray] = {}
        self.rows_count = 0
        if columns := getattr(self.__class__, 'columns'):
            self.columns = columns

    def _internal_query_data(self, column_names: list[str], limit: int | None = None) -> t.Iterator[DataBlock]:
        column_types = {name: self.columns[name].column_type for name in column_names}
        if not self.rows_count:
            block = DataBlock(column_types, 0)
            for name in column_names:
                block.data[name] = np.empty(0, column_types[name].dtype)
            yield block
            return
        for i in range(0, self.rows_count, DEFAULT_BLOCK_SIZE):
            rows = min(self.rows_count, i + DEFAULT_BLOCK_SIZE)
            block = DataBlock(column_types, rows)
            for name in column_names:
                block.data[name] = self.storage[name][i: i + rows]
            yield block
