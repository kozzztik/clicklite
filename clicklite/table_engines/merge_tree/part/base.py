import abc
import json
import typing as t
import logging

import numpy as np
import sqlparse

from clicklite.sql.column_def import parse_column_definition
from clicklite.engine.base import BaseTable, DataBlock, Column, DEFAULT_BLOCK_SIZE
from clicklite.engine.columns.base import BaseColumnType
from clicklite.engine.columns import complex_columns
from clicklite.engine import streams

logger = logging.getLogger(__name__)


class BrokenPartError(Exception):
    pass



class Part(abc.ABC):
    def __init__(self, table: BaseTable, name: str):
        self.table = table
        self.name = name
        self.path = table.path / name
        self.columns: dict[str, Column] | None = None
        self.serialization = None
        self.count = 0
        self.partition_key: t.Any = None
        self.partition_limits: dict[str, np.ndarray] | None = None
        self.primary_key_index = None
        self.checksums = None

    def read_columns(self):
        # columns
        with (self.path / 'columns.txt').open('rt') as f:
            data = f.read().splitlines()
        if not data:
            return
        if len(data) < 2:
            raise BrokenPartError('Bad columns file format')
        if data[0] != 'columns format version: 1':
            raise BrokenPartError('Bad columns file format version')
        try:
            count_str, rest = data[1].split(' ', maxsplit=1)
            count = int(count_str)
        except ValueError:
            raise BrokenPartError('Bad columns file count format')
        if rest != 'columns:':
            raise BrokenPartError('Bad columns file count format')
        data = data[2:]
        if len(data) != count:
            raise BrokenPartError('Bad columns count')
        self.columns = {}
        for field_str in data:
            root_token = sqlparse.parse(field_str)[0]
            column = parse_column_definition([token for token in root_token.tokens if not token.is_whitespace])
            if column.name not in self.table.columns:
                raise BrokenPartError(f'Unknown column {column.name} in part {self.name} of table {self.table.name}')
            self.columns[column.name] = column
        # serialization
        with (self.path / 'serialization.json').open('tr') as f:
            self.serialization = {}
            for item in json.load(f).get('columns', []):
                self.serialization[item.pop("name")] = item

    def read_count(self):
        with (self.path / 'count.txt').open('rt') as f:
            try:
                data = f.read()
                self.count = int(data) if data else 0
            except ValueError:
                raise BrokenPartError('Invalid count file format')

    def read_checksums(self):
        self.checksums = {}
        with (self.path / 'checksums.txt').open('rb') as f:
            compressed = streams.FileStream(f)
            data = compressed.read(28)
            if data != b'checksums format version: 4\n':
                raise BrokenPartError('Unknown checksums file format')
            stream = streams.BytesStream(compressed.read_decompressed())
            num_files = stream.read_var_int()
            for _ in range(num_files):
                name = stream.read(stream.read_var_int()).decode('ascii')
                size = stream.read_var_int()

                lo = stream.read_int('Q')
                hi = stream.read_int('Q')
                hash = (hi << 64) + lo
                # hash = stream.read_uint128()
                is_compressed = stream.read_uint8()
                if is_compressed:
                    uncompressed_size = stream.read_var_int()
                    uncompressed_hash = stream.read_uint128()
                else:
                    uncompressed_size = None
                    uncompressed_hash = None
                self.checksums[name] = (size, (lo, hi), uncompressed_size, uncompressed_hash)

    def read_metadata(self):
        pass
        # self.read_count()
        # self.read_partition_key()

    def read(self):
        self.read_checksums()
        self.read_count()
        self.read_partition_key()
        self.read_columns()
        self.read_primary_index()

    def read_primary_index(self):
        self.primary_key_index = []
        element = self.table.primary_key or self.table.order_by
        if element is None:
            return
        context = self.table.get_table_context()
        column_type = element.get_evaluator(context).column_type
        tree, leafs = column_type.build_streams_tree('')

        with (self.path / 'primary.cidx').open('br') as f:
            compressed_stream = streams.FileStream(f)
            data = []
            while binary_data := compressed_stream.read_decompressed():
                data.append(binary_data)

        stream = streams.BytesStream(b''.join(data))
        for _, node, idx in leafs:
            node[idx] = stream

        while stream.tell() < len(binary_data):
            data = column_type.read_n_items(tree, 1)
            self.primary_key_index.append(data)


    def query_data(self, column_names: list[str], limit: int | None = None, block_size: int=DEFAULT_BLOCK_SIZE) -> t.Iterator[DataBlock]:
        if self.columns is None:
            self.read()
        column_types: dict[str, BaseColumnType] = {}
        columns: dict[str, tuple[BaseColumnType, list, list[tuple[str, list, int]]]] = {}
        for column_name in column_names:
            column = self.columns.get(column_name)
            if column is None:
                raise BrokenPartError(f'Column {column_name} not found in part {self.name}')
            column_type = column.column_type
            column_types[column_name] = column_type
            if self.serialization.get(column_name, {}).get("kind", "").lower() == "sparse":
                column_type = complex_columns.SparseColumn((column_type, column.default_value))
            tree, leafs = column_type.build_streams_tree(column_name)
            columns[column_name] = (column_type, tree, leafs)

        total_row_count = 0  # todo при расчете лимита надо учитывать хвостовые гранулы
        buffer = []
        rows_count = 0
        for data in self._load_columns([], columns):
            buffer.append(data)
            rows_count += len(data[0])
            total_row_count += len(data[0])
            if limit and total_row_count >= limit:
                break
            if rows_count >= block_size:
                block = DataBlock(column_types, rows_count)
                block.data = dict(zip(column_names, list(map(np.concatenate, zip(*buffer)))))
                for name, column_data in block.data.items():
                    if len(column_data) != block.row_count:
                        raise BrokenPartError(
                            f'Column {column_names} have wrong length {len(data)}, expected {block.row_count}'
                        )
                yield block
                buffer.clear()
                rows_count = 0
        if buffer:
            block = DataBlock(column_types, rows_count)
            block.data = dict(zip(column_names, list(map(np.concatenate, zip(*buffer)))))
            for name, data in block.data.items():
                if len(data) != block.row_count:
                    raise BrokenPartError(
                        f'Column {column_names} have wrong length {len(data)}, expected {block.row_count}'
                    )
            yield block

    @abc.abstractmethod
    def _load_columns(self, granules: list[int], columns: dict[str, tuple[BaseColumnType, list, list[tuple[str, list, int]]]]) -> t.Iterator[list[np.ndarray]]:        raise NotImplementedError

    def read_partition_key(self):
        if self.count == 0 or not self.table.partition_by:
            self.partition_key = None
            self.partition_limits = None
            return
        file_path = self.path / 'partition.dat'
        if not file_path.exists():
            if self.table.partition_by:
                raise BrokenPartError('Invalid part partition key')
            self.partition_key = None
            self.partition_limits = None
            return
        self.partition_key = []
        self.partition_limits = {}
        with file_path.open('br') as f:
            stream = streams.BytesStream(f.read())
        context = self.table.get_table_context()
        evaluator = self.table.partition_by.get_evaluator(context)
        column_type = evaluator.column_type
        tree, leafs = column_type.build_streams_tree('')
        for _, node, idx in leafs:
            node[idx] = stream
        data = column_type.read_n_items(tree, 1, False)
        self.partition_key = data[0]
        for column_name, column in evaluator.related_columns.items():
            column_type = column.column_type
            tree, leafs = column_type.build_streams_tree('')

            min_max_path = self.path / f'minmax_{column_name}.idx'
            if not min_max_path.exists():
                raise BrokenPartError(f'Min max for {column_name} not exists')
            with min_max_path.open('br') as min_max_f:
                stream = streams.FileStream(min_max_f)
                for _, node, idx in leafs:
                    node[idx] = stream
                self.partition_limits[column_name] = column_type.read_n_items(tree, 2, False)

    def _build_column_buff_tree(self, name: str, column_type: BaseColumnType) -> tuple[list[list|None], list[tuple[str, list, int]]]:
        tree = []
        leafs = []
        nested_columns = column_type.nested_columns if column_type.nested_columns is not None else {'': column_type}
        for suffix, nested_column_type in nested_columns.items():
            nested_name = '.'.join((name, suffix)) if suffix and not suffix.startswith('.') else name + suffix
            if nested_column_type.nested_columns is None:
                leafs.append((nested_name, tree, len(tree)))
                tree.append(None)
            else:
                nested_tree, nested_leafs = self._build_column_buff_tree(nested_name, nested_column_type)
                leafs.extend(nested_leafs)
                tree.append(nested_tree)
        return tree, leafs

    def __repr__(self):
        return f'{self.name} ({self.count})'
