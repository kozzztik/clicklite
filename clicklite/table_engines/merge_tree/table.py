import pathlib
import typing as t

from clicklite.sql.attach import AttachStatement
from clicklite.engine.base import BaseTable, DataBlock
from clicklite.table_engines.merge_tree.part.wide import WidePart
from clicklite.table_engines.merge_tree.part.compact import CompactPart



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

    def _internal_query_data(self, column_names: list[str], limit: int | None = None) -> t.Iterator[DataBlock]:
        total_rows = 0
        rest = limit
        for part in self.parts.values():
            for block in part.query_data(column_names, limit=rest):
                yield block
                total_rows += block.row_count
                if limit is not None:
                    rest = limit - total_rows
                    if rest <= 0:
                        return


class ReplacingMergeTreeTable(MergeTreeTable):
    def __init__(self, base_path: pathlib.Path, attach_statement: AttachStatement, params: list[str]):
        super().__init__(base_path, attach_statement)
        self.params = params
