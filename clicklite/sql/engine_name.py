import sqlparse

from clicklite.sql.base import SQLSyntaxError, unpack_parenthesis


class EngineName:
    def __init__(self, token: sqlparse.sql.Token):
        if isinstance(token, sqlparse.sql.Function):
            self.name = token.tokens[0].value
            self.params = []
            if len(token.tokens) > 2:
                raise SQLSyntaxError(token.tokens[2])
            params = unpack_parenthesis(token.tokens[1])  # TODO as list?
            for param in params:
                if not isinstance(param, sqlparse.sql.Identifier) or len(param.tokens) != 1:
                    raise SQLSyntaxError(param)
                self.params += param.value
        elif isinstance(token, sqlparse.sql.Identifier) and len(token.tokens) == 1:
            self.name = token.tokens[0].value
            self.params = []
        else:
            raise SQLSyntaxError(token)
