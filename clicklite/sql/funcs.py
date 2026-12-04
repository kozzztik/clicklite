import abc
import datetime
import typing as t
import operator

import sqlparse
import numpy as np

from sqlparse.sql import Token

from clickhouse_driver.columns.numpy.base import NumpyColumn
from clickhouse_driver.columns.numpy import intcolumn
from clickhouse_driver.columns.numpy import datecolumn
from clickhouse_driver.columns.numpy import datetimecolumn
from clickhouse_driver.columns.numpy import tuplecolumn

from clicklite.sql.base import SQLSyntaxError, column_options, unpack_parenthesis


class UnknownIdentifierError(SQLSyntaxError):
    def __init__(self, name: str, token: sqlparse.sql.Token | None = None):
        super().__init__(token, 'Unknown identifier: ' + name)


class EvaluateColumn:
    values: np.ndarray

    def __init__(self, name: str, column_type: NumpyColumn):
        self.name = name
        self.column_type = column_type


class ElementEvaluator(abc.ABC):
    def __init__(self, element: "EvaluateElement", args: list["ElementEvaluator"], column_type: NumpyColumn):
        self.args = args
        self.element = element
        self.column_type = column_type

    @property
    def related_columns(self) -> dict[str, EvaluateColumn]:
        result = {}
        for arg in self.args:
            result.update(arg.related_columns)
        return result

    @abc.abstractmethod
    def evaluate(self, idx: int) -> t.Any:
        raise NotImplementedError


class EvaluateElement(abc.ABC):
    def __init__(self, args: list["EvaluateElement"], token: Token | None):
        self.args = args
        self.token = token

    @classmethod
    def from_sql_token(cls, root_token: sqlparse.sql.Token) -> "EvaluateElement":
        if isinstance(root_token, sqlparse.sql.Function) and len(root_token.tokens) == 2 and isinstance(root_token.tokens[0], sqlparse.sql.Identifier):
            elem_cls = functions_dict.get(root_token.tokens[0].value.lower())
            if elem_cls is None:
                raise UnknownIdentifierError(root_token.tokens[0].value, root_token.tokens[0])
            return elem_cls(Function.arguments_from_sql(root_token.tokens[1]), root_token)
        elif (root_token.ttype in (sqlparse.tokens.Name.Builtin, sqlparse.tokens.Keyword)) or isinstance(root_token, sqlparse.sql.Identifier):
            return ColumnElement(root_token.value, root_token)
        elif isinstance(root_token, sqlparse.sql.Operation):
            tokens = [token for token in root_token.tokens if not token.is_whitespace]
            if len(tokens) != 3 or tokens[1].ttype != sqlparse.tokens.Operator:
                raise SQLSyntaxError(root_token)
            elem_cls = functions_dict.get(tokens[1].value.lower())
            if elem_cls is None:
                raise UnknownIdentifierError(tokens[1].value, tokens[1])
            left = cls.from_sql_token(tokens[0])
            right = cls.from_sql_token(tokens[2])
            return elem_cls([left, right], root_token)
        elif root_token.is_group and isinstance(root_token, sqlparse.sql.Parenthesis):
            tokens = unpack_parenthesis(root_token)
            if len(tokens) == 3 and tokens[1].ttype == sqlparse.tokens.Operator:
                return cls.from_sql_token(sqlparse.sql.Operation(tokens))
            # TODO: Когда под скобками несколько арифметических действий, дело обстоит сложнее, у них есть приоритеты
            raise SQLSyntaxError(root_token)
        elif root_token.ttype == sqlparse.tokens.Literal.Number.Integer:
            return IntegerLiteral(root_token.value, root_token)
        else:
            raise SQLSyntaxError(root_token)

    @abc.abstractmethod
    def get_evaluator(self, context: dict[str, EvaluateColumn]) -> ElementEvaluator:
        raise NotImplementedError


class ColumnEvaluator(ElementEvaluator):
    def __init__(self, element: "EvaluateElement", column: EvaluateColumn):
        super().__init__(element, [], column.column_type)
        self.column = column

    @property
    def related_columns(self) -> dict[str, EvaluateColumn]:
        return {self.column.name: self.column}

    def evaluate(self, idx: int) -> t.Any:
        return self.column.values[idx]


class ColumnElement(EvaluateElement):
    def __init__(self, column_name: str, token: Token | None):
        super().__init__([], token)
        self.column_name = column_name

    def get_evaluator(self, context: dict[str, EvaluateColumn]) -> ElementEvaluator:
        column = context.get(self.column_name)
        if column is None:
            raise UnknownIdentifierError(self.column_name)
        return ColumnEvaluator(self, column)


class Literal(EvaluateElement, ElementEvaluator):
    def __init__(self, value: t.Any, column_type: NumpyColumn, token: Token | None):
        EvaluateElement.__init__(self, [], token)
        ElementEvaluator.__init__(self, self,[], column_type)
        self.value = value
        self.column_type = column_type

    @property
    def related_columns(self) -> dict[str, EvaluateColumn]:
        return {}

    def evaluate(self, idx: int) -> t.Any:
        return self.value

    def get_evaluator(self, context: dict[str, EvaluateColumn]) -> ElementEvaluator:
        return self


class IntegerLiteral(Literal):
    def __init__(self, value: t.Any, token: Token | None):
        try:
            value = int(value)
        except ValueError:
            raise SQLSyntaxError(token)
        # Пока просто самый большой тип результата
        super().__init__(value, intcolumn.NumpyUInt64Column(**column_options), token)

class FunctionEvaluator(ElementEvaluator):
    def __init__(self, element: "EvaluateElement", args: list["ElementEvaluator"], column_type: NumpyColumn, operation: t.Callable):
        super().__init__(element, args, column_type)
        self.operation = operation

    def evaluate(self, idx: int) -> t.Any:
        return self.operation(arg.evaluate(idx) for arg in self.args)


class Function(EvaluateElement):
    name = ''
    operation: t.Callable
    column_type: NumpyColumn
    evaluator_cls = FunctionEvaluator

    def __init_subclass__(cls, **kwargs):
        functions_dict[cls.name.lower()] = cls
        return super().__init_subclass__(**kwargs)

    def get_evaluator(self, context: dict[str, EvaluateColumn]) -> ElementEvaluator:
        return self.evaluator_cls(self, [arg.get_evaluator(context) for arg in self.args], self.column_type, self.operation)

    @classmethod
    def arguments_from_sql(cls, root_token: sqlparse.sql.Parenthesis) -> list[EvaluateElement]:
        tokens = [token for token in root_token.tokens[1:-1] if not token.is_whitespace]
        result = []
        while tokens:
            token = tokens.pop(0)
            if isinstance(token, sqlparse.sql.IdentifierList):
                tokens = [token for token in token.tokens if not token.is_whitespace] + tokens
                continue
            if tokens and tokens[0].ttype == sqlparse.tokens.Literal.Number.Float and tokens[0].value.startswith('.'):
                if isinstance(token, sqlparse.sql.Identifier):
                    token.tokens[0].value += tokens[0].value
                    token.value += tokens[0].value
                    tokens.pop(0)
                else:
                    raise SQLSyntaxError(tokens[0])
            result.append(cls.from_sql_token(token))
            if tokens:
                token = tokens.pop(0)
                if token.value != ',':
                    raise SQLSyntaxError(token)
        return result

    @classmethod
    def from_sql_token(cls, root_token: sqlparse.sql.Function | sqlparse.sql.Parenthesis) -> "EvaluateElement":
        if isinstance(root_token, sqlparse.sql.Parenthesis):
           return FunctionTuple(cls.arguments_from_sql(root_token), root_token)
        else:
            return super().from_sql_token(root_token)


functions_dict: dict[str, type[Function]] = {}


class WrongArgument(SQLSyntaxError):
    def __init__(self, func: Function, arg: EvaluateElement, message: str):
        self.func = func
        self.arg = arg
        super().__init__(arg.token, message=message)


class FunctionToYYYYMM(Function):
    name = 'toYYYYMM'
    column_type = intcolumn.NumpyUInt32Column(**column_options)

    def __init__(self, args: list[EvaluateElement], token: Token | None):
        if len(args) != 1:
            raise SQLSyntaxError(self.token, "Requires exactly one argument")
        super().__init__(args, token)

    def get_evaluator(self, context: dict[str, EvaluateColumn]):
        evaluator = super().get_evaluator(context)
        if not isinstance(evaluator.args[0].column_type, (datecolumn.NumpyDateColumn, datetimecolumn.NumpyDateTimeColumnBase)):
            raise WrongArgument(self, self.args[0], "Must be date/datetime type")
        return evaluator

    @staticmethod
    def operation(date: datetime.date):
        return date.year * 100 + date.month


class FunctionTuple(Function):
    name = 'tuple'
    operation = tuple

    def get_evaluator(self, context: dict[str, EvaluateColumn]) -> ElementEvaluator:
        args = [arg.get_evaluator(context) for arg in self.args]
        column_type = tuplecolumn.TupleColumn([arg.column_type for arg in args], **column_options)
        return self.evaluator_cls(self, args, column_type, self.operation)

class FunctionPlus(Function):
    name = '+'
    operation = operator.add

    def get_evaluator(self, context: dict[str, EvaluateColumn]) -> ElementEvaluator:
        args = [arg.get_evaluator(context) for arg in self.args]
        # TODO определение результирующего типа при арифметических операциях не очевидно
        column_type = None
        return self.evaluator_cls(self, args, column_type, self.operation)


class FunctionMod(FunctionPlus):
    name = '%'
    operation = operator.mod
