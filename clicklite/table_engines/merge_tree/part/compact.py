import numpy as np
import typing as t
import contextlib
import logging

from clicklite.table_engines.merge_tree.part.base import Part, BrokenPartError
from clicklite.engine.base import DataBlock
from clicklite.engine import streams
from clicklite.engine.columns.base import BaseColumnType
from clicklite.engine.columns import complex_columns

logger = logging.getLogger(__name__)

END_OF_GRANULE_FLAG = 1 << 62


class CompactPart(Part):
    marks: list[tuple[np.ndarray, int]] | None = None

    def _read_cmrk3(self) -> list[tuple[np.ndarray, int]]:
        path = self.path / 'data.cmrk3'
        if path.exists():
            compressed = True
        else:
            path = self.path / 'data.mrk3'
            if path.exists():
                compressed = False
            else:
                raise BrokenPartError(f'Marks not found for part {self.name}')

        with path.open('br') as f:
            stream = streams.FileStream(f)
            if compressed:
                stream = streams.CompressedStreamReader(stream)

            granules = []
            while not stream.eof():
                size = 2 * len(self.columns)
                marks = np.frombuffer(stream.read(size * 8), dtype=np.uint64, count=size)
                marks = marks.reshape(len(self.columns), 2)
                rows_count = stream.read_uint64()
                granules.append((marks, rows_count))
        self.marks = granules
        return granules

    def _load_columns(self, granules: list[int], column_names: list[str]) -> t.Iterator[DataBlock]:
        with contextlib.ExitStack() as stack:
            f = (self.path / 'data.bin').open('br')
            stack.enter_context(f)
            compressed_stream = streams.FileStream(f)
            stream = streams.CompressedStreamReader(compressed_stream)
            if self.marks is None:
                self._read_cmrk3()
            column_idxs = {column_name: i for i, column_name in enumerate(self.columns)}

            column_types: dict[str, BaseColumnType] = {}
            columns: dict[str, tuple[int, BaseColumnType, list, list[tuple[str, list, int]]]] = {}
            sparse_columns = set()
            for column_name in column_names:
                column = self.columns.get(column_name)
                if column is None:
                    raise BrokenPartError(f'Column {column_name} not found in part {self.name}')
                if self.serialization.get(column_name, {}).get("kind", "").lower() == "sparse":
                    sparse_columns.add(column_name)
                column_type = column.column_type
                column_types[column_name] = column_type
                if column_name in sparse_columns:
                    column_type = complex_columns.SparseColumn((column_type, column.default_value))
                tree, leafs = column_type.build_streams_tree(column_name)
                columns[column_name] = (column_idxs[column_name], column_type, tree, leafs)

                for _, node, i in leafs:
                    node[i] = stream

            for granule, row_count in self.marks:
                if not row_count:
                    return  # финальная пустая засечка
                block = DataBlock(column_types, row_count)
                for column_name, (column_idx, column_type, tree, leafs) in columns.items():
                    stream.seek_raw(granule[column_idx][0])
                    stream.seek(granule[column_idx][1])
                    block.data[column_name] = column_type.read_n_items(tree, row_count)
                yield block
