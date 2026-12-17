import typing as t
import abc

import numpy as np

from clicklite.engine.columns.base import BaseColumnType
from clicklite.engine.evaluate import formula, Evaluator, ColumnData, UnknownIdentifierError
from clicklite.engine import NOT_SET


DEFAULT_BLOCK_SIZE = 65_535


class DataBlock:
    row_count: int = 0
    columns: dict[str, BaseColumnType]
    data: dict[str, np.ndarray]

    def __init__(self, columns: dict[str, BaseColumnType], row_count: int = 0):
        self.columns = columns
        self.row_count = row_count
        self.data = {}


class BadTableDefinition(Exception):
    pass



class Column:
    name: str
    default_value: t.Any = NOT_SET
    comment: str = ''
    materialized: formula.BaseFormula | None = None
    codec = None
    alias: formula.BaseFormula | None = None
    column_type: BaseColumnType

    def __init__(
            self,
            name: str,
            column_type: BaseColumnType,
            default_value: t.Any = NOT_SET,
            comment: str='',
            materialized: formula.BaseFormula | None = None,
            codec=None,
            alias: formula.BaseFormula | None = None,
            args: tuple = (),
            kwargs: dict = None,
    ):
        self.name = name
        self.column_type = column_type
        self.default_value = default_value
        self.comment = comment
        self.materialized = materialized
        self.codec = codec
        self.alias = alias
        self.args = args
        self.kwargs = kwargs

    def __repr__(self):
        return f'{self.name} ({self.column_type})'


class BaseTable(abc.ABC):
    columns: dict[str, Column]

    def __init__(self, name: str):
        self.name = name
        self.columns = {}

    def get_table_context(self) -> dict[str, ColumnData]:
        return {name: ColumnData(name, column.column_type) for name, column in self.columns.items()}

    def query_data(self, column_names: list[str], limit: int | None = None) -> t.Iterator[DataBlock]:
        table_columns: dict[str, Column] = {}
        alias_columns: dict[str, Evaluator] = {}
        context = self.get_table_context()
        for column_name in column_names:
            column = self.columns.get(column_name)
            if column is None:
                raise UnknownIdentifierError(column_name, self)
            if column.alias:
                evaluator = column.alias.get_evaluator(context)
                alias_columns[column_name] = evaluator
                for rel_column_name in evaluator.related_columns:
                    # TODO может зависеть от других алиасов?
                    rel_column = self.columns.get(rel_column_name)
                    if column is None:
                        raise BadTableDefinition(f"Column {column_name} relates on unknown column {rel_column_name}")
                    table_columns[rel_column_name] = rel_column
            else:
                table_columns[column_name] = column
        request_column_names = list(table_columns)
        for block in self._internal_query_data(request_column_names, limit=limit):
            # TODO: evaluate aliases
            yield block

    @abc.abstractmethod
    def _internal_query_data(self, column_names: list[str], limit: int | None = None) -> t.Iterator[DataBlock]:
        raise NotImplementedError