from clicklite.engine.columns import fixed_columns
from clicklite.engine.columns import string_columns
from clicklite.engine.columns import complex_columns
from clicklite.engine.columns import aggregations

from clicklite.engine.columns.base import BaseColumnType

registry: dict[str, type[BaseColumnType]] = {
    'int8': fixed_columns.Int8Column,
    'uint8': fixed_columns.UInt8Column,
    'int16': fixed_columns.Int16Column,
    'uint16': fixed_columns.UInt16Column,
    'int32': fixed_columns.Int32Column,
    'uint32': fixed_columns.UInt32Column,
    'int64': fixed_columns.Int64Column,
    'uint64': fixed_columns.UInt64Column,
    'float32': fixed_columns.Float32Column,
    'float64': fixed_columns.Float64Column,
    'bool': fixed_columns.BoolColumn,
    'date': fixed_columns.DateColumn,
    'datetime': fixed_columns.DateTimeColumn,
    'datetime64': fixed_columns.DateTime64Column,
    'enum8': fixed_columns.Enum8,
    'enum16': fixed_columns.Enum16,

    # string types
    'string': string_columns.StringColumn,
    'fixedstring': string_columns.FixedStringColumn,
    'uuid': string_columns.UUIDColumn,
    'ipv6': string_columns.IPv6Column,

    # complex types
    'tuple': complex_columns.TupleColumn,
    'map': complex_columns.MapColumn,
    'array': complex_columns.ArrayColumn,
    'lowcardinality': complex_columns.LowCardinalityColumn,

    # aggregations
    'simpleaggregatefunction': aggregations.SimpleAggregateColumn,
    'aggregatefunction': aggregations.AggregateFunctionColumn,
}



