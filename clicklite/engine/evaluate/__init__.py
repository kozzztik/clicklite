import abc
import typing as t

import numpy as np

from clicklite.engine.columns.base import BaseColumnType


class ColumnData:
    values: np.ndarray

    def __init__(self, name: str, column_type: BaseColumnType):
        self.name = name
        self.column_type = column_type


class UnknownIdentifierError(Exception):
    def __init__(self, name: str, parent: t.Any):
        self.parent = parent
        super().__init__('Unknown identifier: ' + name)


class Evaluator(abc.ABC):
    column_type: BaseColumnType

    def __init__(self, *nested: "Evaluator"):
        self.nested = nested

    @property
    def related_columns(self) -> dict[str, ColumnData]:
        result = {}
        for arg in self.nested:
            result.update(arg.related_columns)
        return result

    @abc.abstractmethod
    def evaluate(self, idx: int) -> t.Any:
        raise NotImplementedError


class Evaluatable(t.Protocol):
    @abc.abstractmethod
    def get_evaluator(self, context: dict[str, ColumnData]) -> Evaluator:
        raise NotImplementedError


class ColumnEvaluator(Evaluator):
    def __init__(self, column: ColumnData):
        super().__init__()
        self.column_type = column.column_type
        self.column = column

    @property
    def related_columns(self) -> dict[str, ColumnData]:
        return {self.column.name: self.column}

    def evaluate(self, idx: int) -> t.Any:
        return self.column.values[idx]


class LiteralEvaluator(Evaluator, abc.ABC):
    def __init__(self, value: t.Any):
        super().__init__()
        self.value, self.column_type = self._process_value(value)

    def _process_value(self, value: t.Any) -> tuple[np.generic, BaseColumnType]:
        raise NotImplementedError

    @property
    def related_columns(self) -> dict[str, ColumnData]:
        return {}

    def evaluate(self, idx: int) -> t.Any:
        return self.value


functions_dict = {}


class FunctionEvaluator(Evaluator):
    name: str
    operation: t.Callable

    def __init_subclass__(cls, **kwargs):
        if name := getattr(cls, 'name', None):
            functions_dict[name.lower()] = cls
        return super().__init_subclass__(**kwargs)

    def evaluate(self, idx: int) -> t.Any:
        return self.operation(arg.evaluate(idx) for arg in self.nested)
