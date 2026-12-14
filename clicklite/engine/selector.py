import abc
import typing as t

import numpy as np

from clicklite.engine.base import DataBlock, BaseTable, Column
from clicklite.engine.evaluate.formula import BaseFormula, UnknownIdentifierError, SingleColumnFormula
from clicklite.engine.evaluate import ColumnData


class BaseSelector(abc.ABC):
    ...
    # def __init__(self, column_names, where, order_by, limit):
    #     ...

    @abc.abstractmethod
    def query_data(self) -> t.Iterator[DataBlock]:
        raise NotImplementedError


class TableSelector(BaseSelector):
    def __init__(self, table: BaseTable, columns: dict[str, str| BaseFormula], limit: int | None = None):
        self.table = table
        formulas: dict[str, BaseFormula] = {}
        self.request_columns: dict[str, Column] = {}
        self.limit = limit
        for name, item in columns.items():
            if name == '*':
                for nested_name, nested_column in table.columns.items():
                    self.request_columns[nested_name] = nested_column
                    formulas[nested_name] = SingleColumnFormula(nested_name)
            elif isinstance(item, BaseFormula):
                formulas[name] = item
                for nested_name in item.not_resolved_names:
                    nested_column = table.columns.get(nested_name)
                    if nested_column is None:
                        raise UnknownIdentifierError(nested_name, table)
                    self.request_columns[nested_name] = nested_column
            elif isinstance(item, str):
                column = table.columns.get(name)
                if column is None:
                    raise UnknownIdentifierError(name, table)
                self.request_columns[name] = column
                formulas[name] = SingleColumnFormula(name)
            else:
                raise UnknownIdentifierError(item, table)
        self.context = {name: ColumnData(name, column.column_type) for name, column in self.request_columns.items()}
        self.columns = {name: formula.get_evaluator(self.context) for name, formula in formulas.items()}
        self.column_types = {name: evaluator.column_type for name, evaluator in self.columns.items()}

    def query_data(self) -> t.Iterator[DataBlock]:
        for table_block in self.table.query_data(list(self.request_columns), limit=self.limit):
            # TODO С сортировкой будет сложнее
            # TODO а еще фильтрацию надо сделать
            # TODO и лимит докрутить
            block = DataBlock(self.column_types, table_block.row_count)
            for column_name, column_data in self.context.items():
                # TODO возможно если колонка не вернулась ее надо заполнить дефолтами
                column_data.values = table_block.data[column_name]
            for column_name, evaluator in self.columns.items():
                # TODO тут бы еще добавить колоночное вычисление, будет сильно быстрее
                block.data[column_name] = np.array(
                    [evaluator.evaluate(i) for i in range(block.row_count)],
                    dtype=evaluator.column_type.dtype
                )
            yield block


# class TableFuncSelector(BaseSelector):
#     def __init__(self, column_names: dict[str, str| BaseFormula], limit: int | None = None):
#         ...

class OneRowSelector(BaseSelector):
    def __init__(self, columns: dict[str, BaseFormula]):
        self.columns = {}
        for name, column in columns.items():
            if not_resolved := column.not_resolved_names:
                raise UnknownIdentifierError(not_resolved.pop(), self)
            self.columns[name] = column.get_evaluator({})

    def query_data(self) -> t.Iterator[DataBlock]:
        block = DataBlock({name: column.column_type for name, column in self.columns.items()}, 1)
        for name, evaluator in self.columns.items():
            block.data[name] = np.array([evaluator.evaluate(0)])
        yield block
        return
