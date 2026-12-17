import numpy as np

from clicklite.engine.base import Column
from clicklite.engine.columns import string_columns
from clicklite.table_engines.memory import InMemoryTable


class WarningsTable(InMemoryTable):
    columns = {
        'message': Column('message', string_columns.StringColumn())
    }

    def __init__(self, name: str):
        super().__init__(name)
        self.storage['message'] = np.array([
            b'You are using Clicklite instead of Clickhouse. Functionality is VERY limited.'
        ], dtype=bytes)
        self.rows_count = 1
