from jsonschema import SchemaError
from jsonschema.validators import validator_for


def validate_parameter_schema(schema):
    if not isinstance(schema, dict):
        raise ValueError('PARAMETER_SCHEMA_INVALID')
    try:
        validator_for(schema).check_schema(schema)
    except SchemaError as exc:
        raise ValueError('PARAMETER_SCHEMA_INVALID') from exc

    def walk(node):
        if not isinstance(node, dict):
            return
        for field in node.get('properties', {}).values():
            if not isinstance(field, dict):
                raise ValueError('PARAMETER_SCHEMA_INVALID')
            if 'type' not in field and not any(key in field for key in ('$ref', 'oneOf', 'anyOf', 'allOf')):
                raise ValueError('PARAMETER_TYPE_REQUIRED')
        if node.get('format') == 'excel' and node.get('type') != 'string':
            raise ValueError('PARAMETER_SCHEMA_INVALID')
        for key in ('properties', '$defs', 'definitions', 'patternProperties', 'dependentSchemas'):
            for child in node.get(key, {}).values():
                walk(child)
        for key in ('items', 'additionalProperties', 'contains', 'not', 'if', 'then', 'else'):
            value = node.get(key)
            if isinstance(value, dict):
                walk(value)
            elif isinstance(value, list):
                for child in value:
                    walk(child)
        for key in ('allOf', 'anyOf', 'oneOf', 'prefixItems'):
            for child in node.get(key, []):
                walk(child)
    walk(schema)

