import typing as t

from clicklite.engine.evaluate import Evaluator


functions_dict = {}


class FunctionEvaluator(Evaluator):
    name: str
    operation: t.Callable

    def __init_subclass__(cls, **kwargs):
        if name := getattr(cls, 'name', None):
            functions_dict[name.lower()] = cls
        return super().__init_subclass__(**kwargs)

    def evaluate(self, idx: int) -> t.Any:
        return self.operation(*[arg.evaluate(idx) for arg in self.nested])


class WrongArgument(Exception):
    def __init__(self, func: FunctionEvaluator, arg: Evaluator, message: str):
        self.func = func
        self.arg = arg
        super().__init__(message)
