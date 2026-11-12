from copy import deepcopy
import hashlib
from pathlib import Path
import re


def materialize_input_files(client, claim, spec, work):
    parameters = deepcopy(spec.input_snapshot)
    metadata = {item['parameterName']: item for item in claim.get('inputFiles', [])}
    for name, value in list(parameters.items()):
        if not isinstance(value, str) or not value.startswith('rpa-file://'):
            continue
        item = metadata.get(name)
        if item is None or value != 'rpa-file://' + item['fileId']:
            raise ValueError('INPUT_FILE_METADATA_INVALID')
        file_id = item['fileId']
        extension = Path(item['fileName']).suffix.lower()
        if not re.fullmatch(r'[A-Z0-9]{26}', file_id) or extension not in {'.xlsx', '.xls'}:
            raise ValueError('INPUT_FILE_METADATA_INVALID')
        if not isinstance(item['sizeBytes'], int) or not 0 < item['sizeBytes'] <= 20 * 1024 * 1024:
            raise ValueError('INPUT_FILE_METADATA_INVALID')
        try:
            content = client.download_input_file(spec.execution_id, file_id, spec.agent_id, claim['lease'])
        except Exception as exc:
            raise ValueError('INPUT_FILE_DOWNLOAD_FAILED') from exc
        if len(content) != item['sizeBytes'] or hashlib.sha256(content).hexdigest() != item['sha256']:
            raise ValueError('INPUT_FILE_HASH_MISMATCH')
        directory = (work / 'input-files').resolve()
        directory.mkdir(parents=True, exist_ok=True)
        target = directory / (file_id + extension)
        temporary = target.with_suffix(extension + '.part')
        temporary.write_bytes(content)
        temporary.replace(target)
        parameters[name] = str(target)
    return parameters
