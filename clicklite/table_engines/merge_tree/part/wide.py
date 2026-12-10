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
            data = f.read()

        if compressed:
            compressed = streams.BytesStream(data)
            compressed_data = []
            while data := compressed.read_decompressed():
                compressed_data.append(data)
            data = b''.join(compressed_data)

        marks = np.frombuffer(data, dtype=np.uint64)
        marks = marks.reshape(-1, 3)
        self.marks[column_name] = marks
        return marks

    def _load_columns(self, granules: list[int], column_names: list[str]) -> t.Iterator[DataBlock]:
        with contextlib.ExitStack() as stack:
            column_types: dict[str, BaseColumnType] = {}
            columns: dict[str, tuple[BaseColumnType, list, list[tuple[streams.FileStream, np.ndarray]], list[tuple[str, list, int]]]] = {}
            sparse_columns = set()
            index_marks = None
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
                files = []
                for nested_name, node, idx in leafs:
                    marks = self.marks.get(nested_name)
                    if marks is None:
                        marks = self._read_cmrk2(nested_name)
                    if index_marks is None:
                        index_marks = marks
                    f = (self.path / f'{nested_name}.bin').open('br')
                    files.append((streams.FileStream(f), marks))
                columns[column_name] = (column_type, tree, files, leafs)

            for granule_idx in range(len(index_marks)):
                block = DataBlock(column_types)
                for column_name, (column_type, tree, files, leafs) in columns.items():
                    for (f, marks), (_, node, idx) in zip(files, leafs):
                        granule = marks[granule_idx]
                        block.row_count = rows_count = granule[2]
                        if not rows_count:
                            return  # финальная засечка

                        if granule_idx < len(marks) - 1:
                            end_compressed_pos = marks[granule_idx + 1][0]
                            end_uncompressed_pos = marks[granule_idx + 1][1]
                            if end_compressed_pos != granule[0]:
                                end_uncompressed_pos = -end_uncompressed_pos
                        else:
                            end_compressed_pos, end_uncompressed_pos = f.size, None

                        f.seek(granule[0])
                        # делаем одно гарантированное чтение. Следующая отметка может быть в тот же сжатый блок, но с другим смещением
                        binary_chunks = [f.read_decompressed()]
                        while f.tell() < end_compressed_pos:
                            binary_chunks.append(f.read_decompressed())
                        binary_data = b''.join(binary_chunks)
                        node[idx] = streams.BytesStream(
                            binary_data[granule[1]:]
                        )
                    column_data = column_type.read_n_items(tree, block.row_count)
                    block.data[column_name] = column_data
                yield block
