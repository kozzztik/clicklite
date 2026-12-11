import typing as t
import numpy as np

from clicklite.engine.columns import BaseColumnType, fixed_columns, string_columns
from clicklite.engine.evaluate import LiteralEvaluator
from clicklite.sql.base import SQLSyntaxError


class IntegerLiteral(LiteralEvaluator):
    def _process_value(self, value: t.Any) -> tuple[np.generic, BaseColumnType]:
        try:
            value = int(value)
        except ValueError:
            raise SQLSyntaxError(value)
        # Пока просто самый большой тип результата
        # TODO: а надо бы наименьший
        return np.int64(value), fixed_columns.Int64Column()


class StringLiteral(LiteralEvaluator):
    def _process_value(self, value: t.Any) -> tuple[np.generic, BaseColumnType]:
        return np.str_(value), string_columns.StringColumn()
