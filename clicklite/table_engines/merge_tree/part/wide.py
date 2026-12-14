import numpy as np
import typing as t
import contextlib
import logging

from clicklite.engine.base import DataBlock

from clicklite.table_engines.merge_tree.part.base import Part, BrokenPartError, BaseTable
from clicklite.engine.columns.base import BaseColumnType
from clicklite.engine import streams
from clicklite.engine.columns import complex_columns

logger = logging.getLogger(__name__)


class WidePart(Part):
    marks: dict[str, np.ndarray] = None

    def __init__(self, table: BaseTable, name: str):
        super().__init__(table, name)
        self.marks = {}

    def _read_cmrk2(self, column_name) -> np.ndarray:
        file_name = f'{column_name}.cmrk2'
        if file_name in self.checksums:
            compressed = True
        else:
            file_name = f'{column_name}.mrk2'
            if file_name in self.checksums:
                compressed = False
            else:
                raise BrokenPartError(f'Marks not found for part {self.name} column {column_name}')

        with (self.path / file_name).open('br') as f:
            stream = streams.FileStream(f)
            if compressed:
                stream = streams.CompressedStreamReader(stream)
            raw_data = []
            while not stream.eof():
                raw_data.append(stream.read())
        marks = np.frombuffer(b''.join(raw_data), dtype=np.uint64)
        marks = marks.reshape(-1, 3)
        self.marks[column_name] = marks
        return marks

    def _load_columns(self, granules: list[int], columns: dict[str, tuple[BaseColumnType, list, list[tuple[str, list, int]]]]) -> t.Iterator[list[np.ndarray]]:
        with contextlib.ExitStack() as stack:
            index_marks = None
            for (column_type, tree, leafs) in columns.values():
                for nested_name, node, idx in leafs:
                    marks = self.marks.get(nested_name)
                    if marks is None:
                        marks = self._read_cmrk2(nested_name)
                    if index_marks is None:
                        index_marks = marks
                    f = (self.path / f'{nested_name}.bin').open('br')
                    stack.enter_context(f)
                    node[idx] = streams.CompressedStreamReader(streams.FileStream(f))
                    node[idx].marks = marks

            for granule_idx in range(len(index_marks)):
                data = []
                for column_type, tree, leafs in columns.values():
                    for _, node, idx in leafs:
                        stream = node[idx]
                        granule = stream.marks[granule_idx]
                        if not (rows_count := granule[2]):
                            return  # финальная засечка
                        stream.seek_raw(granule[0])
                        stream.seek(granule[1])
                    data.append(column_type.read_n_items(tree, rows_count))
                yield data
