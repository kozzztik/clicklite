import sqlparse

from clicklite.sql.base import SQLSyntaxError
from clicklite.engine import selector
from clicklite.engine.evaluate import formula
from clicklite.sql.funcs import parse_formula


def _parse_column_element(token: sqlparse.sql.Token) -> formula.BaseFormula | str:
    if token.ttype == sqlparse.tokens.Token.Literal.Number.Integer:
        return parse_formula(token)
    elif isinstance(token, sqlparse.sql.Parenthesis):
        return parse_formula(token)
    else:
        raise SQLSyntaxError(token)


def parse_select_statement(statement: sqlparse.sql.Statement) -> selector.BaseSelector:
    tokens = [token for token in statement.tokens if not token.is_whitespace]
    token = tokens.pop(0)
    if token.value.lower() != 'select':
        raise SQLSyntaxError(token, 'Select statement should start from SELECT keyword')
    # parse columns list
    columns_list = {}
    while tokens:
        token = tokens.pop(0)
        if token.ttype == sqlparse.tokens.Token.Wildcard and token.value == '*':
            columns_list['*'] = '*'
        elif isinstance(token, sqlparse.sql.IdentifierList):
            tokens = [t for t in token.tokens if not t.is_whitespace] + tokens
            continue
        elif token.ttype == sqlparse.tokens.Token.Keyword and token.value == 'FROM':
            tokens = [token, *tokens]
            break
        elif isinstance(token, sqlparse.sql.Identifier):
            nested = [t for t in token.tokens if not t.is_whitespace]
            if len(nested) == 3 and nested[1].value.lower() == 'as':
                columns_list[nested[2].value] = _parse_column_element(nested[0])
            elif len(nested) == 1:
                columns_list[token.value] = _parse_column_element(nested[0])
            else:
                raise NotImplementedError
        else:
            columns_list[token.value] = _parse_column_element(token)
        if tokens:
            token = tokens.pop(0)
            if token.value != ',':
                raise SQLSyntaxError(token)
    if not tokens:
        return selector.OneRowSelector(columns_list)
    raise NotImplementedError


def parse_query(query_str: bytes) -> selector.BaseSelector:
    statements = sqlparse.parse(query_str.decode('utf-8'))
    if len(statements) > 1:
        raise SQLSyntaxError(statements[1], "Expected only one SQL statement")
    if not isinstance(statements[0], sqlparse.sql.Statement):
        raise SQLSyntaxError(statements[1], "Is not a statement")
    statement: sqlparse.sql.Statement = statements[0]
    if statement.tokens[0].value.lower() != 'select':
        raise NotImplementedError
    return parse_select_statement(statement)
