import typing as t
import abc

import numpy as np

from clicklite.engine.columns.base import BaseColumnType
from clicklite.engine.evaluate import formula
from clicklite.engine import NOT_SET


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

    @abc.abstractmethod
    def query_data(self, column_names: list[str], limit: int | None = None) -> t.Iterator[DataBlock]:
        raise NotImplementedError
