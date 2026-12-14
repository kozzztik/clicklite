import socketserver
import functools
import logging

from clicklite.metadata import ClickEngine
from clicklite.network.native.protocol import Protocol
from clicklite.sql.statements.select import parse_query

logger = logging.getLogger(__name__)


class NativeServer(socketserver.BaseRequestHandler):
    def __init__(self, engine, request, client_address, server):
        self.engine = engine
        self.protocol = Protocol(request)
        super().__init__(request, client_address, server)

    def handle(self):
        self.protocol.receive_hello()
        # TODO: check database, user, password
        self.protocol.send_hello()
        self.protocol.receive_addendum()
        logger.debug(f"Connection received {self.client_address}")
        while request := self.protocol.receive_request():
            selector = parse_query(request.query, self.engine, request.client_info.get('database', 'default'))
            in_blocks = list(self.protocol.receive_datablocks(request.compression))
            if in_blocks:
                raise NotImplementedError
            for block in selector.query_data():
                self.protocol.send_datablock(block, request.compression)
            self.protocol.send_end_of_stream()


    @classmethod
    def from_engine(cls, engine: ClickEngine):
        return functools.partial(cls, engine)


# docker run -it --rm --network=host clickhouse/clickhouse-client --host 127.0.0.1 --port 9000 --user default --password default