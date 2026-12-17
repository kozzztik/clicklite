import sqlparse

from clicklite.sql.base import SQLSyntaxError, unpack_parenthesis, unpack_string
from clicklite.engine import selector
from clicklite.metadata import ClickEngine
from clicklite.engine.evaluate import formula
from clicklite.sql.funcs import parse_formula, UnknownIdentifierError
from clicklite.sql.column_def import parse_columns_list_sql


def _parse_column_element(token: sqlparse.sql.Token) -> formula.BaseFormula | str:
    if token.ttype == sqlparse.tokens.Token.Literal.Number.Integer:
        return parse_formula(token)
    elif isinstance(token, sqlparse.sql.Parenthesis):
        return parse_formula(token)
    elif token.ttype == sqlparse.tokens.Token.Name:
        return formula.SingleColumnFormula(token.value)
    elif isinstance(token, sqlparse.sql.Function):
        return parse_formula(token)
    else:
        raise SQLSyntaxError(token)


def parse_select_statement(statement: sqlparse.sql.Statement, engine: ClickEngine, db_name: str) -> selector.BaseSelector:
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
            if token.ttype == sqlparse.tokens.Token.Keyword and token.value.lower() == 'from':
                tokens = [token, *tokens]
                break
            elif token.value != ',':
                raise SQLSyntaxError(token)
    if not tokens:
        return selector.OneRowSelector(columns_list)
    token = tokens.pop(0)
    if token.value.lower() != 'from':
        raise SQLSyntaxError(token)
    token = tokens.pop(0)
    if isinstance(token, sqlparse.sql.Identifier):
        source_name: str = token.value
        if '.' in source_name:
            source_database, source_name = source_name.split('.', 1)
        else:
            source_database = db_name
        db = engine.databases.get(source_database)
        if db is None:
            raise UnknownIdentifierError(source_database)
        source_table = db.tables.get(source_name)
        if source_table is None:
            raise UnknownIdentifierError(source_name)
        source = selector.TableSelector(source_table, columns_list)
    elif isinstance(token, sqlparse.sql.Function) and token.tokens[0].value.lower() == 'viewifpermitted':
        # особый случай, тут особый синтаксис
        nested_tokens = unpack_parenthesis(token.tokens[1])
        pos = None
        for i, nested_token in enumerate(nested_tokens):
            if nested_token.ttype == sqlparse.tokens.Token.Keyword and nested_token.value.lower() == 'else':
                pos = i
                break
        if pos is None:
            raise SQLSyntaxError(token, "viewIfPermitted should have ELSE condition")
        source_selector = parse_select_statement(sqlparse.sql.Statement(nested_tokens[:pos]), engine, db_name)
        nested_tokens = nested_tokens[pos + 1:]
        if not nested_tokens:
            raise SQLSyntaxError(token, "viewIfPermitted ELSE is empty")
        if isinstance(nested_tokens[0], sqlparse.sql.Function) and nested_tokens[0].tokens[0].value.lower() == 'null':
            # тоже похоже особый случай, null идет без select
            args_tokens = unpack_parenthesis(nested_tokens[0].tokens[1])
            if len(args_tokens) != 1:
                raise SQLSyntaxError(nested_tokens[0].tokens[1], 'Null require exacly one argument')
            if args_tokens[0].ttype != sqlparse.tokens.Token.Literal.String.Single:
                raise SQLSyntaxError(args_tokens[0], 'Null argument must be field definition string')
            value = unpack_string(args_tokens[0], "'")
            nested_tokens = [token for token in sqlparse.parse(value)[0].tokens if not token.is_whitespace]
            columns = parse_columns_list_sql(nested_tokens)
            else_selector = selector.NullSelector(columns)
        elif nested_tokens[0].value.lower() == 'select':
            else_selector = parse_select_statement(sqlparse.sql.Statement(nested_tokens), engine, db_name)
        else:
            raise SQLSyntaxError(nested_tokens[0])
        source = selector.ViewIfPermittedSelector(source_selector, else_selector)
    else:
        # Todo function
        raise SQLSyntaxError(token)

    if tokens and tokens[0].ttype == sqlparse.tokens.Token.Keyword and tokens[0].value.lower() == 'limit':
        token = tokens.pop(0)
        if not tokens:
            raise SQLSyntaxError(token)
        token = tokens.pop(0)
        if token.ttype != sqlparse.tokens.Token.Literal.Number.Integer:
            raise SQLSyntaxError(token)
        try:
            source.limit = int(token.value)
        except ValueError:
            raise SQLSyntaxError(token)

    if tokens:
        raise NotImplementedError

    return source


def parse_query(query_str: bytes, engine: ClickEngine, db: str) -> selector.BaseSelector:
    statements = sqlparse.parse(query_str.decode('utf-8'))
    if len(statements) > 1:
        raise SQLSyntaxError(statements[1], "Expected only one SQL statement")
    if not isinstance(statements[0], sqlparse.sql.Statement):
        raise SQLSyntaxError(statements[1], "Is not a statement")
    statement: sqlparse.sql.Statement = statements[0]
    if statement.tokens[0].value.lower() != 'select':
        raise NotImplementedError
    return parse_select_statement(statement, engine, db)
