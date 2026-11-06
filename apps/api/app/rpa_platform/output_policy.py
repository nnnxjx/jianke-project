"""Version-manifest switch for optional business-result collection."""


def result_enabled(manifest: dict) -> bool:
    if 'outputs' not in manifest:
        return False
    outputs = manifest['outputs']
    if not isinstance(outputs, dict):
        raise ValueError('OUTPUTS_CONFIG_INVALID')
    enabled = outputs.get('enabled', False)
    if type(enabled) is not bool:
        raise ValueError('OUTPUTS_CONFIG_INVALID')
    return enabled
