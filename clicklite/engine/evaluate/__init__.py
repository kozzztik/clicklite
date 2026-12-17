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


class EvaluationError(Exception):
    pass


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

    @abc.abstractmethod
    def evaluate_column(self, count: int) -> np.ndarray:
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

    def evaluate_column(self, count: int) -> np.ndarray:
        if count > len(self.column.values):
            raise EvaluationError()
        return self.column.values[:count]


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

    def evaluate_column(self, count: int) -> np.ndarray:
        return np.array([self.value], dtype=self.column_type.dtype) * count
