import sqlparse

from clicklite.sql.base import SQLSyntaxError, IdentifierString, String, unpack_parenthesis, unpack_string, unpack_int
from clicklite.sql.funcs import parse_formula
from clicklite.engine.columns import registry
from clicklite.engine import NOT_SET
from clicklite.engine.base import Column
from clicklite.engine.evaluate import literals, formula, funcs
from clicklite.engine.columns.base import BaseColumnType


class ColumnDef:
    name = ''
    type_str: str = ''
    default = NOT_SET
    comment: str = ''
    materialized: formula.BaseFormula = None
    codec = None
    alias: formula.BaseFormula = None
    enum_values: dict | None = None

    def parse_type(self, token: sqlparse.sql.Token) -> BaseColumnType:
        if token.ttype in (sqlparse.tokens.Token.Name.Builtin, sqlparse.tokens.Token.Keyword):
            type_name, args, kwargs = token.value.lower(), tuple(), {}
        elif isinstance(token, sqlparse.sql.Identifier):
            type_name, args, kwargs = token.value.lower(), tuple(), {}
        elif isinstance(token, sqlparse.sql.Function):
            type_name = token.tokens[0].value
            tokens = unpack_parenthesis(token.tokens[1], as_list=True)
            if all(isinstance(x, sqlparse.sql.Comparison) for x in tokens):
                # enum
                args = tuple()
                kwargs = {}
                for param_token in tokens:
                    elems = [x for x in param_token.tokens if not x.is_whitespace]
                    if len(elems) != 3 or elems[1].value != '=':
                        raise SQLSyntaxError(param_token)
                    kwargs[unpack_string(elems[0], "'")] = unpack_int(elems[2])
            else:
                args_list = []
                for nested_token in tokens:
                    if isinstance(nested_token, (sqlparse.sql.Identifier, sqlparse.sql.Function)) or nested_token.ttype in (sqlparse.tokens.Token.Keyword, sqlparse.tokens.Token.Name.Builtin):
                        name = nested_token.tokens[
                            0].value if isinstance(nested_token, sqlparse.sql.Function) else nested_token.value
                        name = name.lower()
                        if name in registry:
                            args_list.append(self.parse_type(nested_token))
                        elif nested_type := funcs.functions_dict.get(name):
                            args_list.append(nested_type)
                        else:
                            raise SQLSyntaxError(nested_token)
                    elif nested_token.ttype == sqlparse.tokens.Literal.Number.Integer:
                        args_list.append(literals.IntegerLiteral(nested_token.value).value)
                    else:
                        raise SQLSyntaxError(nested_token)
                args = tuple(args_list)
                kwargs = {}
        else:
            raise SQLSyntaxError(token)
        column_type = registry.get(type_name.lower())
        if not column_type:
            raise SQLSyntaxError(token, "Unknown column type")
        return column_type(args, kwargs)

    def __init__(self, tokens: list[sqlparse.sql.Token]):
        # name
        token = tokens.pop(0)
        # иногда парсер понимает тип как часть идентификатора, чиним
        if isinstance(token, sqlparse.sql.Identifier) and len(token.tokens) > 1:
            tokens = [t for t in token.tokens[1:] if not t.is_whitespace] + tokens
            token = token.tokens[0]
        if token.ttype == sqlparse.tokens.Token.Name:
            self.name = IdentifierString(token).value
        elif isinstance(token, sqlparse.sql.Identifier) and len(token.tokens) == 1:
            self.name = token.tokens[0].value
        else:
            raise SQLSyntaxError(token)
        # type
        token = tokens.pop(0)

        self.type_str = token.value
        column_type = self.parse_type(token)

        while tokens:
            token = tokens.pop(0)
            if token.value == 'DEFAULT' and token.is_keyword:
                self.default = tokens.pop(0)
            elif token.value == 'COMMENT' and token.is_keyword:
                token = tokens.pop(0)
                self.comment = String(token).value
            elif token.value == 'MATERIALIZED' and token.is_keyword:
                token = tokens.pop(0)
                self.materialized = parse_formula(token)
            elif isinstance(token, sqlparse.sql.Function) and token.tokens[0].value == 'CODEC':
                self.codec = token.tokens[1]
            elif token.value == 'ALIAS' and token.is_keyword:
                token = tokens.pop(0)
                self.alias = parse_formula(token)
            else:
                raise SQLSyntaxError(token)

        self.new_type = Column(self.name, column_type, self.default, self.comment, self.materialized, self.codec, self.alias)

    @classmethod
    def parse_columns_list_sql(cls, tokens: list[sqlparse.sql.Token]) -> dict[str, Column]:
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
                result[field.name] = field.new_type
                column_tokens = []
            else:
                column_tokens.append(token)
        if column_tokens:
            field = cls(column_tokens)
            result[field.name] = field.new_type
        return result

    def __repr__(self):
        return f'{self.name} ({self.type_str})'
