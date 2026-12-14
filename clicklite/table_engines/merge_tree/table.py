import pathlib
import typing as t

from clicklite.engine.evaluate import ColumnData
from clicklite.sql.attach import AttachStatement
from clicklite.engine.base import BaseTable, DataBlock, Column, BadTableDefinition
from clicklite.table_engines.merge_tree.part.wide import WidePart
from clicklite.table_engines.merge_tree.part.compact import CompactPart
from clicklite.engine.evaluate import Evaluator



class MergeTreeTable(BaseTable):
    def __init__(self, base_path: pathlib.Path, attach_statement: AttachStatement):
        super().__init__(attach_statement.name)
        self.uuid = attach_statement.uuid
        self.path = base_path / str(self.uuid)[:3] / str(self.uuid)
        self.columns = attach_statement.columns
        self.primary_key = attach_statement.primary_key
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
                if (path / 'data.bin').exists():
                    part = CompactPart(self, name)
                else:
                    part = WidePart(self, name)
                part.read_metadata()
                self.parts[name] = part

    def __repr__(self):
        return f'{self.name} ({len(self.parts)} parts)'

    def get_table_context(self) -> dict[str, ColumnData]:
        return {name: ColumnData(name, column.column_type) for name, column in self.columns.items()}

    def query_data(self, column_names: list[str], limit: int | None = None) -> t.Iterator[DataBlock]:
        # TODO этому место в базовом классе
        part_columns: dict[str, Column] = {}
        alias_columns: dict[str, Evaluator] = {}
        context = self.get_table_context()
        for column_name in column_names:
            column = self.columns.get(column_name)
            if column is None:
                raise NotImplementedError  # virtual columns
            if column.alias:
                evaluator = column.alias.get_evaluator(context)
                alias_columns[column_name] = evaluator
                for rel_column_name in evaluator.related_columns:
                    # TODO может зависеть от других алиасов?
                    rel_column = self.columns.get(rel_column_name)
                    if column is None:
                        raise BadTableDefinition(f"Column {column_name} relates on unknown column {rel_column_name}")
                    part_columns[rel_column_name] = rel_column
            else:
                part_columns[column_name] = column
        total_rows = 0
        part_column_names = list(part_columns)
        rest = limit
        for part in self.parts.values():
            for block in part.query_data(part_column_names, limit=rest):
                yield block
                total_rows += block.row_count
                if limit is not None:
                    rest = limit - total_rows
                    if rest <= 0:
                        return
            # TODO: evaluate aliases


class ReplacingMergeTreeTable(MergeTreeTable):
    def __init__(self, base_path: pathlib.Path, attach_statement: AttachStatement, params: list[str]):
        super().__init__(base_path, attach_statement)
        self.params = params
