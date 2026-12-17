import uuid
import pathlib
import re

import sqlparse

from clicklite.engine.base import BaseTable
from clicklite.sql.attach import AttachStatement
from clicklite.table_engines.merge_tree.table import MergeTreeTable, ReplacingMergeTreeTable
from clicklite.table_engines import system


atomic_pattern = re.compile(r"^ATTACH DATABASE _ UUID '([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})'\nENGINE = Atomic\n$", re.I)
memory_pattern = re.compile(r"ATTACH DATABASE ([a-zA-Z_]\w*)\nENGINE = Memory\n", re.I)


class BaseMetaData:
    def __init__(self, name: str):
        self.name = name
        self.tables: dict[str, BaseTable] = {}

    def __repr__(self):
        return f'{self.__class__.__name__}: {self.name}'

class MetaDataMemory(BaseMetaData):
    pass


class MetaDataAtomic(BaseMetaData):
    def __init__(self, base_path: pathlib.Path, name: uuid.UUID):
        super().__init__(str(name))
        self.base_path = base_path
        self.read_tables()

    def read_tables(self):
        storage_path = self.base_path / 'store'
        for sql_path in (storage_path / self.name[:3] / self.name).glob('*.sql'):
            with sql_path.open('rt') as f:
                data = f.read()

            statements = sqlparse.parse(data)
            if len(statements) > 1:
                raise NotImplementedError()
            attach = AttachStatement(statements[0])
            attach.name = name = sql_path.stem

            if attach.engine.name == 'MergeTree':
                self.tables[name] = table = MergeTreeTable(storage_path, attach)
                table.read_parts_metadata()
            elif attach.engine.name in ('ReplacingMergeTree', 'AggregatingMergeTree'):
                self.tables[name] = table = ReplacingMergeTreeTable(storage_path, attach, params=attach.engine.params)
                table.read_parts_metadata()
            else:
                raise NotImplementedError


class ClickEngine:
    def __init__(self, storage_path: pathlib.Path):
        self.storage_path = storage_path
        self.databases = None

    def _mount_system_tables(self):
        system_db = self.databases.get('system')
        if system_db is None:
            raise NotImplementedError
        system_db.tables['warnings'] = system.WarningsTable('warnings')

    def read_metadata(self):
        path = self.storage_path / 'metadata'
        self.databases = {}
        for sql_path in path.glob('*.sql'):
            with sql_path.open('rt') as f:
                data = f.read()
            name = sql_path.stem
            if match := atomic_pattern.match(data):
                self.databases[name] = MetaDataAtomic(self.storage_path, uuid.UUID(match.group(1)))
            elif match := memory_pattern.match(data):
                self.databases[name] = MetaDataMemory(match.group(1))
            else:
                raise NotImplemented()
        self._mount_system_tables()
        return self.databases
