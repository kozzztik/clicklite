import abc

from clicklite.engine.evaluate import Evaluatable, Evaluator, ColumnData, UnknownIdentifierError, ColumnEvaluator


class BaseFormula(Evaluatable, abc.ABC):
    @property
    @abc.abstractmethod
    def not_resolved_names(self) -> set[str]:
        raise NotImplementedError



class NestedFormula(BaseFormula):
    def __init__(self, evaluator: type[Evaluator], args: list[BaseFormula]):
        self.args = args
        self.evaluator_cls = evaluator

    @property
    def not_resolved_names(self) -> set[str]:
        result = set()
        for arg in self.args:
            result.update(arg.not_resolved_names)
        return result

    def get_evaluator(self, context: dict[str, ColumnData]) -> Evaluator:
        return self.evaluator_cls(*(arg.get_evaluator(context) for arg in self.args))


class SingleColumnFormula(BaseFormula):
    def __init__(self, name: str):
        self.name = name

    @property
    def not_resolved_names(self) -> set[str]:
        return set(self.name)

    def get_evaluator(self, context: dict[str, ColumnData]) -> Evaluator:
        column_data = context.get(self.name)
        if column_data is None:
            raise UnknownIdentifierError(self.name, self)
        return ColumnEvaluator(column_data)


class SimpleFormula(BaseFormula):
    def __init__(self, evaluator):
        self.evaluator = evaluator

    @property
    def not_resolved_names(self) -> set[str]:
        return set()

    def get_evaluator(self, context: dict[str, ColumnData]) -> Evaluator:
        return self.evaluator
