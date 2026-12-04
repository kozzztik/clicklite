import sqlparse

from clickhouse_driver.columns.numpy.service import column_by_type
from clickhouse_driver.columns.numpy import intcolumn
from clickhouse_driver.context import Context


column_options = {'context': Context()}
column_options['context'].client_settings = {'strings_as_bytes': True}
column_options['context'].settings = {'use_client_time_zone': True}
column_by_type['Enum8'] = intcolumn.NumpyUInt8Column
column_by_type['Enum16'] = intcolumn.NumpyUInt16Column


class SQLSyntaxError(Exception):
    def __init__(self, token: sqlparse.sql.Token, message: str | None = None):
        self.token = token
        super().__init__(message or token)


class String:
    quote_char = "'"

    def __init__(self, token: sqlparse.sql.Token):
        self.token = token
        if token.ttype[0] != 'Literal' or token.ttype[1] != 'String':
            raise SQLSyntaxError(token)
        if token.value[0] != self.quote_char or token.value[-1] != self.quote_char:
            raise SQLSyntaxError(token)
        self.value = token.value[1:-1]


class IdentifierString:
    quote_char = '`'

    def __init__(self, token: sqlparse.sql.Token):
        self.token = token
        if token.value[0] != self.quote_char or token.value[-1] != self.quote_char:
            raise SQLSyntaxError(token)
        self.value = token.value[1:-1]


class IdentifierList:
    def __init__(self, root_token: sqlparse.sql.Token):
        self.tokens = []
        if not root_token.is_group or not isinstance(root_token, sqlparse.sql.Parenthesis):
            raise SQLSyntaxError(root_token)
        tokens = [token for token in root_token.tokens if not token.is_whitespace]
        if tokens[0].value != '(':
            raise SQLSyntaxError(tokens[0])
        if tokens[-1].value != ')':
            raise SQLSyntaxError(tokens[-1])
        tokens = tokens[1:-1]
        while tokens:
            token = tokens.pop(0)
            if isinstance(token, sqlparse.sql.IdentifierList) and len(token.tokens) > 1:
                tokens = [token for token in token.tokens[1:] if not token.is_whitespace] + tokens
                token = token.tokens[0]
            if isinstance(token, sqlparse.sql.Identifier) and len(token.tokens) == 1:
                name = token.tokens[0].value
                if tokens and tokens[0].ttype and tokens[0].ttype[0] == 'Literal' and tokens[0].ttype[2] == 'Float':
                    token = tokens.pop(0)
                    name += token.value
                self.tokens.append(name)
            elif token.is_keyword:
                self.tokens.append(token.value)
            elif token.ttype and token.ttype[1] == 'Builtin':
                self.tokens.append(token.value)
            else:
                raise SQLSyntaxError(token)
            if tokens:
                token = tokens.pop(0)
                if not token.value == ',':
                    raise SQLSyntaxError(token)
