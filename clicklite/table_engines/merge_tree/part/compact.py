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

    def _load_columns(self, granules: list[int], columns: dict[str, tuple[BaseColumnType, list, list[tuple[str, list, int]]]]) -> t.Iterator[list[np.ndarray]]:
        with contextlib.ExitStack() as stack:
            f = (self.path / 'data.bin').open('br')
            stack.enter_context(f)
            compressed_stream = streams.FileStream(f)
            stream = streams.CompressedStreamReader(compressed_stream)
            if self.marks is None:
                self._read_cmrk3()
            column_idxs_dict = {column_name: i for i, column_name in enumerate(self.columns)}
            column_idxs = [column_idxs_dict[column_name] for column_name in columns]
            for (column_type, tree, leafs) in columns.values():
                for _, node, i in leafs:
                    node[i] = stream

            for granule, row_count in self.marks:
                if not row_count:
                    return  # финальная пустая засечка
                data = []
                for column_idx, (column_type, tree, leafs) in zip(column_idxs, columns.values()):
                    stream.seek_raw(granule[column_idx][0])
                    stream.seek(granule[column_idx][1])
                    data.append(column_type.read_n_items(tree, row_count, False))
                yield data
