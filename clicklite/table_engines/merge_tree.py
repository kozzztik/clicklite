import json
import abc
import pathlib
import typing as t
import contextlib

import numpy as np
import sqlparse
from clickhouse_driver.streams.compressed import CompressedBlockInputStream

from clicklite.sql.column_def import ColumnDef
from clicklite.sql.funcs import EvaluateColumn
from clicklite.sql.attach import AttachStatement


class BrokenPartError(Exception):
    pass

class BaseTable(abc.ABC):
    @abc.abstractmethod
    def query_data(self, limit=1000):
        raise NotImplementedError


class MergeTreeTable(BaseTable):
    def __init__(self, base_path: pathlib.Path, attach_statement: AttachStatement):
        self.uuid = attach_statement.uuid
        self.path = base_path / str(self.uuid)[:3] / str(self.uuid)
        self.name = attach_statement.name
        self.columns = attach_statement.columns
        self.order_by = attach_statement.order_by
        self.settings = attach_statement.settings
        self.partition_by = attach_statement.partition_by
        self.ttl = attach_statement.ttl
        self.comment = attach_statement.comment
        self.parts = {}

    def read_parts_metadata(self):
        for path in self.path.iterdir():
            if path.is_dir() and path.name != 'detached':
                name = path.name
                part = Part(self, name)
                part.read_metadata()
                self.parts[name] = part

    def __repr__(self):
        return f'{self.name} ({len(self.parts)} parts)'

    def get_table_context(self) -> dict[str, EvaluateColumn]:
        return {name: EvaluateColumn(name, column.column_type) for name, column in self.columns.items()}

    def query_data(self, limit=1000) -> t.Iterator[dict[str, np.ndarray]]:
        for part in self.parts.values():
            yield from part.query_data()


class Part:
    def __init__(self, table: MergeTreeTable, name: str):
        self.table = table
        self.name = name
        self.path = table.path / name
        self.columns = None
        self.serialization = None
        self.count = 0
        self.partition_key: t.Any = None
        self.partition_limits: dict[str, np.ndarray] | None = None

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
            column = ColumnDef([token for token in root_token.tokens if not token.is_whitespace])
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

    def read_metadata(self):
        self.read_count()
        self.read_partition_key()

    def read(self):
        self.read_count()
        self.read_partition_key()
        self.read_columns()

    def query_data(self, block_size=65_536) -> t.Iterator[dict[str, np.ndarray]]:
        if self.columns is None:
            self.read_columns()

        with contextlib.ExitStack() as stack:
            column_files = {}
            for column_name, column in self.columns.items():
                if column_name in self.serialization and self.serialization[column_name].get("kind", "").lower() == "sparse":
                    # sparse columns are not supported yet
                    continue
                f = (self.path / f'{column_name}.bin').open('rb')
                stack.enter_context(f)
                f.seek(0, 2)
                file_size = f.tell()
                f.seek(0)
                column_files[column_name] = (f, column, file_size)
            buffer = {}
            while True:
                for column_name, (f, column, file_size) in column_files.items():
                    column_data = buffer.get(column_name, [])
                    if len(column_data) > 0:
                        column_buffer = [column_data]
                        column_block_size = len(column_data)
                    else:
                        column_buffer = []
                        column_block_size = 0
                    while column_block_size < block_size and f.tell() < file_size:
                        block_stream = CompressedBlockInputStream(f, {})
                        binary_data = block_stream.read_block()
                        # count = len(binary_data) / column.column_type.dtype.itemsize
                        # column_data = column.column_type.read_items(count, binary_data)
                        column_data = np.frombuffer(binary_data, column.column_type.dtype.newbyteorder('<'))
                        column_buffer.append(column_data)
                        column_block_size += len(column_data)
                    if column_buffer:
                        buffer[column_name] = np.concatenate(column_buffer)
                min_column = min(len(v) for v in buffer.values())
                if not min_column:
                    break
                block = {}
                for column_name, column_data in buffer.items():
                    block[column_name] = column_data[:block_size]
                    buffer[column_name] = column_data[block_size:]
                yield block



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
            context = self.table.get_table_context()
            evaluator = self.table.partition_by.get_evaluator(context)
            data = evaluator.column_type.read_items(1, f)
            self.partition_key = data[0]
            for column_name, column in evaluator.related_columns.items():
                column_type = column.column_type
                min_max_path = self.path / f'minmax_{column_name}.idx'
                if not min_max_path.exists():
                    raise BrokenPartError(f'Min max for {column_name} not exists')
                with min_max_path.open('br') as min_max_f:
                    self.partition_limits[column_name] = column_type.read_items(2, min_max_f)

    def __repr__(self):
        return f'{self.name} ({self.count})'


class ReplacingMergeTreeTable(MergeTreeTable):
    def __init__(self, base_path: pathlib.Path, attach_statement: AttachStatement, params: list[str]):
        super().__init__(base_path, attach_statement)
        self.params = params
