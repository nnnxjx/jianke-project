from jsonschema import SchemaError
from jsonschema.validators import validator_for


class ParameterValidationError(ValueError):
    def __init__(self, details):
        super().__init__('PARAMETERS_INVALID')
        self.details = details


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


def validate_parameters(schema: dict, parameters: dict) -> None:
    validate_parameter_schema(schema)
    try:
        validator = validator_for(schema)
    except SchemaError as exc:
        raise ValueError('PARAMETER_SCHEMA_INVALID') from exc
    details = []
    for error in validator(schema).iter_errors(parameters):
        path = '.'.join(str(part) for part in error.absolute_path)
        if error.validator == 'required':
            for field in error.validator_value:
                if field not in error.instance:
                    details.append({'path': '.'.join(filter(None, [path, field])), 'message': '必填参数未填写'})
        else:
            labels = {'type': '参数类型不正确', 'minLength': '内容长度不足', 'maxLength': '内容过长',
                      'minimum': '数值小于允许范围', 'maximum': '数值大于允许范围', 'enum': '参数值不在可选范围',
                      'additionalProperties': '包含未定义参数'}
            details.append({'path': path or '$', 'message': labels.get(error.validator, '参数不符合流程定义')})
    if details:
        raise ParameterValidationError(details)
