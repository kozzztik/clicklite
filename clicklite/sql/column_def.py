import sqlparse
from clickhouse_driver.columns.service import get_column_by_spec

from clicklite.sql.base import SQLSyntaxError, IdentifierString, String, column_options, unpack_parenthesis
from clicklite.sql.funcs import EvaluateElement


class ColumnDef:
    name = ''
    type_str: str = ''
    default = None
    comment = ''
    materialized = None
    codec = None
    alias = None
    enum_values: dict | None = None

    def __init__(self, tokens: list[sqlparse.sql.Token]):
        # name
        token = tokens.pop(0)
        # иногда парсер понимает тип как часть идентификатора, чиним
        if len(token.tokens) > 1:
            tokens = [t for t in token.tokens[1:] if not t.is_whitespace] + tokens
            token = token.tokens[0]
        self.name = IdentifierString(token).value
        # type
        token = tokens.pop(0)
        self.type_str = token.value
        if 'AggregateFunction' in token.value:
            self.column_type = None # TODO
        else:
            if isinstance(token, sqlparse.sql.Function) and token.value.startswith('Enum'):
                spec = token.tokens[0].value
            else:
                spec = self.type_str
            self.column_type = get_column_by_spec(spec, column_options, use_numpy=True)
        # rest
        while tokens:
            token = tokens.pop(0)
            if token.value == 'DEFAULT' and token.is_keyword:
                self.default = tokens.pop(0)
            elif token.value == 'COMMENT' and token.is_keyword:
                token = tokens.pop(0)
                self.comment = String(token).value
            elif token.value == 'MATERIALIZED' and token.is_keyword:
                token = tokens.pop(0)
                self.materialized = EvaluateElement.from_sql_token(token)
            elif isinstance(token, sqlparse.sql.Function) and token.tokens[0].value == 'CODEC':
                self.codec = token.tokens[1]
            elif token.value == 'ALIAS' and token.is_keyword:
                self.alias = tokens.pop(0)
            else:
                raise SQLSyntaxError(token)

    @classmethod
    def parse_columns_list_sql(cls, root_token: sqlparse.sql.Parenthesis):
        if not root_token.is_group:
            raise SQLSyntaxError(root_token)
        tokens = unpack_parenthesis(root_token)
        result = {}
        column_tokens = []
        while tokens:
            token = tokens.pop(0)
            if isinstance(token, sqlparse.sql.IdentifierList):
                # это парсер не очень хорошо понимает
                tokens = [t for t in token.tokens[1:] if not t.is_whitespace] + tokens
                token = token.tokens[0]
            if token.value == ',':
                field = cls(column_tokens)
                result[field.name] = field
                column_tokens = []
            else:
                column_tokens.append(token)
        if column_tokens:
            field = cls(column_tokens)
            result[field.name] = field
        return result

    def __repr__(self):
        return f'{self.name} ({self.type_str})'
