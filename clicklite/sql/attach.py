import typing as t

import sqlparse
import uuid as uuid_lib

from clicklite.sql.base import SQLSyntaxError, String, unpack_parenthesis
from clicklite.sql.column_def import parse_columns_list_sql
from clicklite.engine.base import Column
from clicklite.engine.evaluate import formula
from clicklite.sql.engine_name import EngineName
from clicklite.sql.funcs import parse_function, parse_formula


class AttachStatement:
    entity: str = ''
    name: str = ''
    uuid: uuid_lib.UUID | None = None
    columns: dict[str, Column]
    engine: EngineName
    order_by: formula.BaseFormula | None = None
    settings: dict[str, t.Any]
    partition_by: formula.BaseFormula | None = None
    primary_key: formula.BaseFormula | None = None
    ttl: formula.BaseFormula | None = None
    comment: str = ''

    def __init__(self, statement: sqlparse.sql.Statement):
        tokens = [token for token in statement.tokens if not token.is_whitespace]
        token = tokens.pop(0)
        self.settings = {}

        if token.value != 'ATTACH' or not token.is_keyword:
            raise SQLSyntaxError(token)
        # attach kind (table/part)
        token = tokens.pop(0)
        if not token.is_keyword or token.value not in ('TABLE', 'PART'):
            raise SQLSyntaxError(token)
        self.entity = token.value
        if token.value not in ('TABLE',):
            raise NotImplementedError()
        # name
        token = tokens.pop(0)
        if token.is_keyword:
            raise SQLSyntaxError(token)
        self.name = token.value
        # UUID
        token = tokens.pop(0)
        if token.value != 'UUID' or not token.is_keyword:
            raise SQLSyntaxError(token)
        token = tokens.pop(0)
        if token.is_keyword:
            raise SQLSyntaxError(token)
        self.uuid = uuid_lib.UUID(String(token).value)
        # columns
        token = tokens.pop(0)
        if not isinstance(token, sqlparse.sql.Parenthesis):
            raise SQLSyntaxError(token)
        self.columns = parse_columns_list_sql(unpack_parenthesis(token))
        # Engine
        token = tokens.pop(0)
        if token.value != 'ENGINE' or not token.is_keyword:
            raise SQLSyntaxError(token)
        token = tokens.pop(0)
        if token.value != '=':
            raise SQLSyntaxError(token)
        token = tokens.pop(0)
        self.engine = EngineName(token)

        # rest
        while tokens:
            token = tokens.pop(0)
            if token.value == 'ORDER BY' and token.is_keyword:
                token = tokens.pop(0)
                if isinstance(token, sqlparse.sql.Identifier) and len(token.tokens) > 1 and token.tokens[1].value == '\n':
                    tokens = token.tokens[2:] + tokens
                    token = token.tokens[0]
                self.order_by = parse_function(token)
            elif token.value == 'SETTINGS':
                token = tokens.pop(0)
                if not isinstance(token, sqlparse.sql.Comparison):
                    raise SQLSyntaxError(token)
                self.settings[token.left.value] = token.right.value
                if tokens and tokens[0].value != 'COMMENT':
                    # TODO тут должен быть список, но у меня все случаи из одной настройки
                    # эта строчка чтобы отловить
                    raise SQLSyntaxError(tokens[0])
            elif token.value == 'PARTITION' and token.is_keyword:
                token = tokens.pop(0)
                if not token.value == 'BY' or not token.is_keyword:
                    raise SQLSyntaxError(token)
                token = tokens.pop(0)
                self.partition_by = parse_function(token)
            elif token.value == 'TTL':
                token = tokens.pop(0)
                if isinstance(token, sqlparse.sql.Identifier) and len(token.tokens) > 1 and token.tokens[1].value == '\n':
                    tokens = token.tokens[2:] + tokens
                    token = token.tokens[0]
                if isinstance(token, sqlparse.sql.Operation):
                    self.ttl = parse_formula(token)
                else:
                    raise SQLSyntaxError(token)
            elif token.value == 'COMMENT' and token.is_keyword:
                token = tokens.pop(0)
                self.comment = String(token).value
            elif token.value == 'PRIMARY KEY' and token.is_keyword:
                token = tokens.pop(0)
                self.primary_key = parse_function(token)
            else:
                raise SQLSyntaxError(token)
