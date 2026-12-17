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
    quote_char = "`'"

    def __init__(self, token: sqlparse.sql.Token):
        self.token = token
        if token.value[0] == token.value[-1]:
            if token.value[0] not in self.quote_char:
                raise SQLSyntaxError(token)
            self.value = token.value[1:-1]
        else:
            self.value = token.value


def unpack_parenthesis(root_token: sqlparse.sql.Parenthesis, as_list=False) -> list[sqlparse.sql.Token]:
    if not root_token.is_group or not isinstance(root_token, sqlparse.sql.Parenthesis):
        raise SQLSyntaxError(root_token)
    tokens = [token for token in root_token.tokens if not token.is_whitespace]
    if tokens[0].value != '(':
        raise SQLSyntaxError(tokens[0])
    if tokens[-1].value != ')':
        raise SQLSyntaxError(tokens[-1])
    tokens = tokens[1:-1]
    if not as_list:
        return tokens
    flat_tokens = []
    while tokens:
        token = tokens.pop(0)
        if isinstance(token, sqlparse.sql.IdentifierList):
            # это парсер не очень хорошо понимает
            tokens = [t for t in token.tokens[1:] if not t.is_whitespace] + tokens
            token = token.tokens[0]
        flat_tokens.append(token)
        if tokens:
            token = tokens.pop(0)
            if token.value != ',':
                raise SQLSyntaxError(token)
    return flat_tokens


def unpack_list(root_token: sqlparse.sql.Token) -> list[sqlparse.sql.Token]:
    if not root_token.is_group or not isinstance(root_token, sqlparse.sql.IdentifierList):
        raise SQLSyntaxError(root_token)
    tokens = [token for token in root_token.tokens if not token.is_whitespace]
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
        result.append(token)
        if tokens:
            token = tokens.pop(0)
            if token.value != ',':
                raise SQLSyntaxError(token)
    return result


def unpack_string(root_token: sqlparse.sql.Token, quotes='"') -> str:
    if root_token.ttype != sqlparse.tokens.Token.Literal.String.Single:
        raise SQLSyntaxError(root_token)
    value = root_token.value
    if len(value) < 2 or (value[0] != quotes) or (value[-1] != quotes):
        raise SQLSyntaxError(root_token, f"Expected quotes: {quotes}")
    return value[1:-1]


def unpack_int(root_token: sqlparse.sql.Token) -> int:
    if root_token.ttype != sqlparse.tokens.Token.Literal.Number.Integer:
        raise SQLSyntaxError(root_token)
    try:
        return int(root_token.value)
    except ValueError:
        raise SQLSyntaxError(root_token, f"Not an integer: {root_token.value}")
