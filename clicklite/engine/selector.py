import abc
import typing as t

import numpy as np

from clicklite.engine.base import DataBlock
from clicklite.engine.evaluate.formula import BaseFormula, UnknownIdentifierError


class BaseSelector(abc.ABC):
    ...
    # def __init__(self, column_names, where, order_by, limit):
    #     ...

    @abc.abstractmethod
    def query_data(self) -> t.Iterator[DataBlock]:
        raise NotImplementedError


# class TableSelector(BaseSelector):
#     def __init__(self, column_names, where, order_by, limit, table):
#         ...


# class TableFuncSelector(BaseSelector):
#     def __init__(self):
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
