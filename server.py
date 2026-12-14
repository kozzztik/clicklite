import socketserver
import pathlib
import logging

import sqlparse

from clicklite.metadata import ClickEngine

from clicklite.network.native.handler import NativeServer

logger = logging.getLogger(__name__)

HOST = 'localhost'
PORT = 9000

BASE_DIR = pathlib.Path(__name__).parent.parent / 'clickhouse2'


def start_server(host=HOST, port=PORT):
    sqlparse.engine.grouping.MAX_GROUPING_TOKENS = 20_000
    engine = ClickEngine(pathlib.Path(BASE_DIR))
    logger.warning(f"Reading metadata...")
    engine.read_metadata()
    logger.warning(f"Metadata is ready.")

    with socketserver.ThreadingTCPServer((host, port), NativeServer.from_engine(engine)) as server:
        logger.warning(f"Server started on {host}:{port}. Listening...")
        server.serve_forever()

if __name__ == '__main__':
    start_server('0.0.0.0')
