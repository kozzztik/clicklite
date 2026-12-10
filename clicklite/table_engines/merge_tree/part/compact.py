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
            if compressed:
                compressed = streams.FileStream(f)
                compressed_data = []
                while data := compressed.read_decompressed():
                    compressed_data.append(data)
                stream = streams.BytesStream(b''.join(compressed_data))
            else:
                stream = streams.BytesStream(f.read())

        granules = []
        while stream.tell() < stream.size:
            size = 2 * len(self.columns)
            marks = np.frombuffer(stream.read(size * 8), dtype=np.uint64, count=size)
            marks = marks.reshape(len(self.columns), 2)
            rows_count = stream.read_uint64()
            granules.append((marks, rows_count))
        self.marks = granules
        return granules

    def _read_column_granule(self, compressed: streams.FileStream, column_idx: int, granule_idx: int) -> streams.BytesStream:
        granule = self.marks[granule_idx][0]
        start_compressed_pos, start_uncompressed_pos = granule[column_idx]
        if column_idx < len(granule) - 1:
            end_compressed_pos, end_uncompressed_pos = granule[column_idx + 1]
        elif granule_idx < len(self.marks) - 1:
            end_compressed_pos, end_uncompressed_pos = self.marks[granule_idx + 1][0][0]
            if end_compressed_pos != start_compressed_pos:
                end_uncompressed_pos = -end_uncompressed_pos
        else:
            end_compressed_pos, end_uncompressed_pos = compressed.size, 0
        compressed.seek(start_compressed_pos)
        # делаем одно гарантированное чтение. Следующая отметка может быть в тот же сжатый блок, но с другим смещением
        binary_chunks = [compressed.read_decompressed()]
        while compressed.tell() < end_compressed_pos:
            binary_chunks.append(compressed.read_decompressed())
        binary_data = b''.join(binary_chunks)
        return streams.BytesStream(binary_data[start_uncompressed_pos:])

    def _load_columns(self, granules: list[int], column_names: list[str]) -> t.Iterator[DataBlock]:
        with contextlib.ExitStack() as stack:
            f = (self.path / 'data.bin').open('br')
            stack.enter_context(f)
            compressed_stream = streams.FileStream(f)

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
                tree, leafs = self._build_column_buff_tree(column_name, column_type)
                columns[column_name] = (column_idxs[column_name], column_type, tree, leafs)

            for granule_idx, (granule, row_count) in enumerate(self.marks):
                if not row_count:
                    return  # финальная пустая засечка
                block = DataBlock(column_types, row_count)
                for column_name, (column_idx, column_type, tree, leafs) in columns.items():
                    stream = self._read_column_granule(compressed_stream, column_idx, granule_idx)
                    for _, node, i in leafs:
                        node[i] = stream
                    block.data[column_name] = column_type.read_n_items(tree, row_count)
                yield block
