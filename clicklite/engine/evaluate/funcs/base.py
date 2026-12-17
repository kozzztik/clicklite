import typing as t

import numpy as np

from clicklite.engine.evaluate import Evaluator


functions_dict = {}


class FunctionEvaluator(Evaluator):
    name: str
    operation: t.Callable
    column_operation: t.Callable | None = None

    def __init_subclass__(cls, **kwargs):
        if name := getattr(cls, 'name', None):
            functions_dict[name.lower()] = cls
        return super().__init_subclass__(**kwargs)

    def evaluate(self, idx: int) -> t.Any:
        return self.operation(*[arg.evaluate(idx) for arg in self.nested])

    def evaluate_column(self, count: int) -> np.ndarray:
        if self.column_operation is not None:
            return self.column_operation(*[arg.evaluate_column(count) for arg in self.nested])
        return np.array(
            [self.evaluate(i) for i in range(count)],
            dtype=self.column_type.dtype
        )


class WrongArgument(Exception):
    def __init__(self, func: FunctionEvaluator, arg: Evaluator, message: str):
        self.func = func
        self.arg = arg
        super().__init__(message)
