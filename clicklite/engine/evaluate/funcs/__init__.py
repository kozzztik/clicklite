import datetime
import operator

import numpy as np

from clicklite.engine.evaluate import Evaluator
from clicklite.engine.evaluate.funcs.base import FunctionEvaluator, WrongArgument, functions_dict
from clicklite.engine.columns import fixed_columns, complex_columns, BaseColumnType


class FunctionToYYYYMM(FunctionEvaluator):
    name = 'toYYYYMM'
    column_type = fixed_columns.UInt32Column()

    def __init__(self, *nested: Evaluator):
        if len(nested) != 1:
            raise WrongArgument(self, self,"Requires exactly one argument")
        if not isinstance(nested[0].column_type, fixed_columns.DATE_COLUMNS):
            raise WrongArgument(self, nested[0], "Must be date/datetime type")
        super().__init__(*nested)

    @staticmethod
    def operation(date: datetime.date):
        return date.year * 100 + date.month

    def column_operation(self, column: np.ndarray) -> np.ndarray:
        # TODO columnar eval, check this
        # .astype('<i8').view(np.ndarray).item().year
        raise NotImplementedError
        return column.item().year * 100 + column.item().month


class FunctionTuple(FunctionEvaluator):
    name = 'tuple'
    operation = tuple

    def __init__(self, *nested: Evaluator):
        self.column_type = complex_columns.TupleColumn(tuple(arg.column_type for arg in nested))
        super().__init__(*nested)

    def evaluate_column(self, count: int) -> np.ndarray:
        structured = np.empty(count, dtype=self.column_type.dtype)
        for i, nested in enumerate(self.nested):
            structured[str(i)] = nested.evaluate_column(count)
        return structured


class FunctionPlus(FunctionEvaluator):
    name = '+'
    operation = operator.add
    column_operation = np.add

    def __init__(self, *nested: Evaluator):
        for arg in nested:
            if arg.column_type.__class__ not in fixed_columns.INT_COLUMNS:
                raise WrongArgument(self, arg, "Only integers operations supported")
        # TODO определение результирующего типа при арифметических операциях не очевидно
        self.column_type = fixed_columns.Int64Column()
        super().__init__(*nested)


class FunctionMod(FunctionPlus):
    name = '%'
    operation = operator.mod
    column_operation = np.mod


class FunctionMin(FunctionPlus):
    name = 'min'
    operation = min
    column_operation = np.minimum


class FunctionMax(FunctionPlus):
    name = 'max'
    operation = max
    column_operation = np.maximum


# misc not implemented functions

class FunctionMapKeys(FunctionEvaluator):
    name = 'mapKeys'

    def __init__(self, *nested: Evaluator):
        if len(nested) != 1:
            raise WrongArgument(self, self, "Requires exactly one argument")
        nested_column_type = nested[0].column_type
        if not isinstance(nested_column_type, complex_columns.MapColumn):
            raise WrongArgument(self, nested[0], "Argument must be a Map column")
        self.nested_column_type: complex_columns.MapColumn = nested_column_type
        self.column_type = self._get_column_type()
        super().__init__(*nested)

    def _get_column_type(self) -> BaseColumnType:
        return self.nested_column_type.keys

    def operation(self, *arg):
        raise NotImplementedError


class FunctionMapValues(FunctionMapKeys):
    name = 'mapValues'

    def _get_column_type(self) -> BaseColumnType:
        return self.nested_column_type.values

    def operation(self, *arg):
        raise NotImplementedError


class FunctionToIntervalDay(FunctionMapKeys):
    name = 'toIntervalDay'


# Not implemented aggregation functions.

class FunctionSum(FunctionEvaluator):
    name = 'sum'


class FunctionUniq(FunctionEvaluator):
    name = 'uniq'


class FunctionUniqCombined(FunctionEvaluator):
    name = 'uniqCombined'


class FunctionAnyLast(FunctionEvaluator):
    name = 'anyLast'


class FunctionGroupArray(FunctionEvaluator):
    name = 'groupArray'


class FunctionGroupUniqArrayArray(FunctionEvaluator):
    name = 'groupUniqArrayArray'
