import sqlparse

from clicklite.engine import evaluate
from clicklite.engine.evaluate import literals, funcs, formula

from clicklite.sql.base import SQLSyntaxError, unpack_parenthesis, unpack_string


class UnknownIdentifierError(SQLSyntaxError):
    def __init__(self, name: str, token: sqlparse.sql.Token | None = None):
        super().__init__(token, 'Unknown identifier: ' + name)


def parse_formula(root_token: sqlparse.sql.Token) -> formula.BaseFormula:
    if isinstance(root_token, sqlparse.sql.Function) and len(root_token.tokens) == 2 and isinstance(root_token.tokens[0], sqlparse.sql.Identifier):
        elem_cls: type[evaluate.Evaluator] = funcs.functions_dict.get(root_token.tokens[0].value.lower())
        if elem_cls is None:
            raise UnknownIdentifierError(root_token.tokens[0].value, root_token.tokens[0])
        return formula.NestedFormula(elem_cls, parse_function_arguments(root_token.tokens[1]))
    elif (root_token.ttype in (sqlparse.tokens.Name.Builtin, sqlparse.tokens.Keyword)) or isinstance(root_token, sqlparse.sql.Identifier):
        return formula.SingleColumnFormula(root_token.value)
    elif isinstance(root_token, sqlparse.sql.Operation):
        tokens = [token for token in root_token.tokens if not token.is_whitespace]
        if len(tokens) != 3 or tokens[1].ttype != sqlparse.tokens.Operator:
            raise SQLSyntaxError(root_token)
        elem_cls: type[evaluate.Evaluator] = funcs.functions_dict.get(tokens[1].value.lower())
        if elem_cls is None:
            raise UnknownIdentifierError(tokens[1].value, tokens[1])
        left = parse_formula(tokens[0])
        right = parse_formula(tokens[2])
        return formula.NestedFormula(elem_cls, [left, right])
    elif root_token.is_group and isinstance(root_token, sqlparse.sql.Parenthesis):
        tokens = unpack_parenthesis(root_token)  # TODO as list?
        if len(tokens) == 3 and tokens[1].ttype == sqlparse.tokens.Operator:
            return parse_formula(sqlparse.sql.Operation(tokens))
        elif len(tokens) == 1 and isinstance(tokens[0], sqlparse.sql.Operation):
            return parse_formula(tokens[0])
        # TODO: Когда под скобками несколько арифметических действий, дело обстоит сложнее, у них есть приоритеты
        raise SQLSyntaxError(root_token)
    elif root_token.ttype == sqlparse.tokens.Literal.Number.Integer:
        return formula.SimpleFormula(literals.IntegerLiteral(root_token.value))
    elif root_token.ttype == sqlparse.tokens.Literal.String.Single:
        return formula.SimpleFormula(literals.StringLiteral(unpack_string(root_token, quotes="'")))
    else:
        raise SQLSyntaxError(root_token)


def parse_function(root_token: sqlparse.sql.Function | sqlparse.sql.Parenthesis) -> formula.BaseFormula:
    if isinstance(root_token, sqlparse.sql.Parenthesis):
        return formula.NestedFormula(funcs.FunctionTuple, parse_function_arguments(root_token))
    else:
        return parse_formula(root_token)


def parse_function_arguments(root_token: sqlparse.sql.Parenthesis) -> list[formula.BaseFormula]:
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
        result.append(parse_function(token))
        if tokens:
            token = tokens.pop(0)
            if token.value != ',':
                raise SQLSyntaxError(token)
    return result