import pathlib
import typing as t

import numpy as np
import sqlparse
from clicklite.sql.column_def import ColumnDef
from clicklite.sql.funcs import EvaluateColumn
from clicklite.sql.attach import AttachStatement


class BrokenPartError(Exception):
    pass


class MergeTreeTable:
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
        self.read_parts()

    def read_parts(self):
        for path in self.path.iterdir():
            if path.is_dir() and path.name != 'detached':
                name = path.name
                part = Part(self, name)
                part.read()
                self.parts[name] = part

    def __repr__(self):
        return f'{self.name} ({len(self.parts)} parts)'

    def get_table_context(self) -> dict[str, EvaluateColumn]:
        return {name: EvaluateColumn(name, column.column_type) for name, column in self.columns.items()}


class Part:
    def __init__(self, table: MergeTreeTable, name: str):
        self.table = table
        self.name = name
        self.path = table.path / name
        self.columns = {}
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
        for field_str in data:
            root_token = sqlparse.parse(field_str)[0]
            column = ColumnDef([token for token in root_token.tokens if not token.is_whitespace])
            if column.name not in self.table.columns:
                raise BrokenPartError(f'Unknown column {column.name} in part {self.name} of table {self.table.name}')
            self.columns[column.name] = column

    def read_count(self):
        with (self.path / 'count.txt').open('rt') as f:
            try:
                data = f.read()
                self.count = int(data) if data else 0
            except ValueError:
                raise BrokenPartError('Invalid count file format')

    def read(self):
        self.read_columns()
        self.read_count()
        self.read_partition_key()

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
