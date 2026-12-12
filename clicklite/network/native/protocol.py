import socket
import dataclasses
import logging

from clickhouse_driver import defines, clientinfo, queryprocessingstage
from clickhouse_driver.protocol import ServerPacketTypes, ClientPacketTypes

from clicklite import server_revision, server_version_major, server_version_minor
from clicklite.engine.streams import BinaryMixins, BytesStream
from clicklite.engine.base import DataBlock

logger = logging.getLogger(__name__)


class ProtocolError(Exception):
    pass


class ConnectionClosed(Exception):
    pass


@dataclasses.dataclass
class QueryRequest:
    query_id: bytes | None = None
    client_info: dict | None = None
    settings: dict | None = None
    query_settings: dict | None = None
    query: bytes | None = None
    compression: int = 0


class Protocol(BinaryMixins):
    server_name = b'Clicklite server'
    server_version_patch = 0
    password_complexity_rules: list[bytes] = []

    def __init__(self, s: socket.socket):
        super().__init__()
        self.s = s
        self.client_info = {}
        self.used_revision = None

    def write(self, buffer, /):
        self.s.send(buffer)

    def read(self, size=-1) -> bytes:
        data = self.s.recv(size)
        if size != 0 and not data:
            raise ConnectionClosed()
        return data

    def eof(self) -> bool:
        return False

    def receive_hello(self):
        packet_type = self.read_var_int()
        if packet_type != ClientPacketTypes.HELLO:
            raise ProtocolError('Unexpected packed type')
        self.client_info['name'] = self.read_string()
        self.client_info['version_major'] = self.read_var_int()
        self.client_info['version_minor'] = self.read_var_int()
        self.client_info['revision'] = revision = self.read_var_int()
        self.used_revision = min(revision, server_revision)
        self.client_info['database'] = self.read_string()
        self.client_info['user'] = self.read_string()
        self.client_info['password'] = self.read_string()
        logging.debug('Hello received')

    def send_hello(self):
        self.write_var_int(ServerPacketTypes.HELLO)
        self.write_string(self.server_name)
        self.write_var_int(server_version_major)
        self.write_var_int(server_version_minor)
        self.write_var_int(server_revision)

        if self.used_revision >= defines.DBMS_MIN_REVISION_WITH_SERVER_TIMEZONE:
            self.write_string(b'UTC')  # server timezone

        if self.used_revision >= defines.DBMS_MIN_REVISION_WITH_SERVER_DISPLAY_NAME:
            self.write_string(self.server_name)

        if self.used_revision >= defines.DBMS_MIN_REVISION_WITH_VERSION_PATCH:
            self.write_var_int(self.server_version_patch)

        if self.used_revision >= defines.DBMS_MIN_PROTOCOL_VERSION_WITH_PASSWORD_COMPLEXITY_RULES:
            self.write_var_int(len(self.password_complexity_rules))
            for rule in self.password_complexity_rules:
                self.write_string(rule)

        if self.used_revision >= defines.DBMS_MIN_REVISION_WITH_INTERSERVER_SECRET_V2:
            self.write_uint64(0)  # whatever
        logging.debug('Hello sent')

    def receive_addendum(self):
        if (
                self.used_revision >= defines.DBMS_MIN_PROTOCOL_VERSION_WITH_ADDENDUM and
                self.used_revision >= defines.DBMS_MIN_PROTOCOL_VERSION_WITH_QUOTA_KEY
        ):
            self.client_info['quota_key'] = self.read_string()

    def send_pong(self):
        self.write_var_int(ServerPacketTypes.PONG)

    def receive_request(self) -> QueryRequest | None:
        try:
            packet_type = self.read_var_int()
        except ConnectionClosed:
            return None
        while True:
            if packet_type == ClientPacketTypes.QUERY:
                request = self._receive_query()

                return request
            elif packet_type == ClientPacketTypes.PING:
                self.send_pong()
            elif packet_type == ClientPacketTypes.HELLO:
                self.send_hello()
            else:
                raise ProtocolError("Unexpected packet type")

    def _receive_query(self):
        request = QueryRequest()
        request.query_id = self.read_string()
        request.client_info = self._receive_client_info()

        if self.used_revision < defines.DBMS_MIN_REVISION_WITH_SETTINGS_SERIALIZED_AS_STRINGS:
            raise ProtocolError('Not supported revision')
        request.settings = {}
        while True:
            name = self.read_string()
            if not name:
                break
            flags = self.read_uint8()
            value = self.read_string()
            request.settings[name] = (flags, value)

        if self.used_revision >= defines.DBMS_MIN_REVISION_WITH_INTERSERVER_SECRET:
            self.read_string()  # interserver secret

        if self.read_var_int() != queryprocessingstage.QueryProcessingStage.COMPLETE:
            raise ProtocolError('Expected complete mark')

        request.compression = self.read_var_int()
        request.query = self.read_string()

        request.query_settings = {}
        if self.used_revision >= defines.DBMS_MIN_PROTOCOL_VERSION_WITH_PARAMETERS:
            while True:
                name = self.read_string()
                if not name:
                    break
                flags = self.read_uint8()
                value = self.read_string()
                request.query_settings[name] = (flags, value)
        return request

    def _receive_client_info(self) -> dict:
        client_info = {}
        if self.used_revision < defines.DBMS_MIN_REVISION_WITH_CLIENT_INFO:
            return client_info
        client_info['query_kind'] = query_kind = self.read_uint8()
        if query_kind == clientinfo.ClientInfo.QueryKind.NO_QUERY:
            return client_info
        client_info['initial_user'] = self.read_string()
        client_info['initial_query_id'] = self.read_string()
        client_info['initial_address'] = self.read_string()

        if self.used_revision >= defines.DBMS_MIN_PROTOCOL_VERSION_WITH_INITIAL_QUERY_START_TIME:
            client_info['initial_query_start_time_microseconds'] = self.read_uint64()

        client_info['interface'] = self.read_uint8()
        client_info['os_user'] = self.read_string()
        client_info['client_hostname'] = self.read_string()
        client_info['client_name'] = self.read_string()
        client_info['client_version_major'] = self.read_var_int()
        client_info['client_version_minor'] = self.read_var_int()
        client_info['client_revision'] = self.read_var_int()

        if self.used_revision >= defines.DBMS_MIN_REVISION_WITH_QUOTA_KEY_IN_CLIENT_INFO:
            client_info['quota_key'] = self.read_string()

        if self.used_revision >= defines.DBMS_MIN_PROTOCOL_VERSION_WITH_DISTRIBUTED_DEPTH:
            client_info['distributed_depth'] = self.read_var_int()

        if self.used_revision >= defines.DBMS_MIN_REVISION_WITH_VERSION_PATCH:
            client_info['client_version_patch'] = self.read_var_int()

        if self.used_revision >= defines.DBMS_MIN_REVISION_WITH_OPENTELEMETRY:
            have_telemetry = self.read_uint8()
            if have_telemetry:
                client_info['opentelemetry'] = telemetry = {}
                telemetry['trace_id'] = self.read_uint128()
                telemetry['span_id'] = self.read_uint64()
                telemetry['tracestate'] = self.read_string()
                telemetry['trace_flags'] = self.read_uint8()

        if self.used_revision >= defines.DBMS_MIN_REVISION_WITH_PARALLEL_REPLICAS:
            client_info['collaborate_with_initiator'] = self.read_var_int()
            client_info['count_participating_replicas'] = self.read_var_int()
            client_info['number_of_current_replica'] = self.read_var_int()

        return client_info

    def receive_datablocks(self, compression: int):
        while True:
            packet = self.read_var_int()
            if packet != ClientPacketTypes.DATA:
                raise ProtocolError("Expected data packet")

            if self.used_revision >= defines.DBMS_MIN_REVISION_WITH_TEMPORARY_TABLES:
                table_name = self.read_string()
            else:
                table_name = b''

            if compression:
                # TODO это наивная реализация. Тут нужно буферезированное чтение
                stream = BytesStream(self.read_decompressed())
            else:
                stream = self

            block_info = {}
            if self.used_revision >= defines.DBMS_MIN_REVISION_WITH_BLOCK_INFO:
                while True:
                    field_num = stream.read_var_int()
                    if field_num == 0:
                        break
                    elif field_num == 1:
                        value = stream.read_uint8()
                    elif field_num == 2:
                        value = stream.read_int32()
                    else:
                        raise NotImplementedError
                    block_info[field_num] = value
            columns_count = stream.read_var_int()
            rows_count = stream.read_var_int()
            columns = {}
            for i in range(columns_count):
                name = stream.read_string().decode('ascii')
                column_type = stream.read_string()
                columns[name] = column_type
                if not rows_count:
                    continue
                raise NotImplementedError
            if not rows_count:
                return
            block = DataBlock(columns, rows_count)
            block.table_name = table_name
            yield block

    def send_datablock(self, block: DataBlock, compression: int):
        self.write_var_int(ServerPacketTypes.DATA)
        if self.used_revision >= defines.DBMS_MIN_REVISION_WITH_TEMPORARY_TABLES:
            self.write_string(b'')
        # TODO это наивная реализация. Тут нужно буферезированное чтение

        if compression:
            stream = BytesStream()
        else:
            stream = self

        if self.used_revision >= defines.DBMS_MIN_REVISION_WITH_BLOCK_INFO:
            stream.write_var_int(1)
            stream.write_uint8(0)  # is overflows
            stream.write_var_int(2)
            stream.write_int32(-1)  # bucket num
            stream.write_var_int(0)

        stream.write_var_int(len(block.columns))
        stream.write_var_int(block.row_count)

        for column_name, column_type in block.columns.items():
            stream.write_string(column_name.encode('ascii'))
            stream.write_string(bytes(column_type))
            if self.used_revision >= defines.DBMS_MIN_REVISION_WITH_CUSTOM_SERIALIZATION:
                stream.write_uint8(0)
            tree, leafs = column_type.build_streams_tree(column_name)
            for _, node, i in leafs:
                node[i] = stream
            column_type.write_n_items(tree, block.data[column_name])

    def send_end_of_stream(self):
        self.write_var_int(ServerPacketTypes.END_OF_STREAM)
