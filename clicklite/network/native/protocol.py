import socket
import dataclasses

from clickhouse_driver import defines, clientinfo, queryprocessingstage
from clickhouse_driver.protocol import ServerPacketTypes, ClientPacketTypes

from clicklite import server_revision, server_version_major, server_version_minor
from clicklite.engine.streams import BinaryMixins


class ProtocolError(Exception):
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
        print(self.s.getblocking())
        self.client_info = {}
        self.used_revision = None

    def write(self, buffer, /):
        self.s.send(buffer)

    def read(self, size=-1) -> bytes:
        data = self.s.recv(size)
        print(data)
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
        print('========== hello received =============')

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
        print('========== hello sended =============')

    def receive_addendum(self):
        if (
                self.used_revision >= defines.DBMS_MIN_PROTOCOL_VERSION_WITH_ADDENDUM and
                self.used_revision >= defines.DBMS_MIN_PROTOCOL_VERSION_WITH_QUOTA_KEY
        ):
            self.client_info['quota_key'] = self.read_string()

    def send_pong(self):
        self.write_var_int(ServerPacketTypes.PONG)

    def receive_request(self):
        packet_type = self.read_var_int()
        while True:
            if packet_type == ClientPacketTypes.QUERY:
                request = self._receive_query()
                ...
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