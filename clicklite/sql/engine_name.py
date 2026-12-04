import sqlparse

from clicklite.sql.base import SQLSyntaxError


class EngineName:
    def __init__(self, token: sqlparse.sql.Token):
        if isinstance(token, sqlparse.sql.Function):
            self.name = token.tokens[0].value
            self.params = []
            params = token.tokens[1].tokens
            if len(token.tokens) > 2:
                raise SQLSyntaxError(token.tokens[2])
            if params[0].value != '(':
                raise SQLSyntaxError(params[0])
            if params[-1].value != ')':
                raise SQLSyntaxError(params[-1])
            params = params[1: -1]
            for param in params:
                if not isinstance(param, sqlparse.sql.Identifier) or len(param.tokens) != 1:
                    raise SQLSyntaxError(param)
                self.params += param.value
        elif isinstance(token, sqlparse.sql.Identifier) and len(token.tokens) == 1:
            self.name = token.tokens[0].value
            self.params = []
        else:
            raise SQLSyntaxError(token)
