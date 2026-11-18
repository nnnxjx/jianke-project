from pathlib import Path
import hashlib

import pytest

from agent_runtime import LocalAgentRunner, RunSpec
from test_agent_runtime import DirectPythonEnvironment, FakeClient


class FileClient(FakeClient):
    content = b'validated workbook bytes'
    file_id = 'F' * 26

    def claim(self, agent_id):
        claim = super().claim(agent_id)
        claim['inputFiles'] = [{'fileId': self.file_id, 'parameterName': 'excelPath', 'fileName': '商品.xlsx',
                               'sha256': hashlib.sha256(self.content).hexdigest(), 'sizeBytes': len(self.content)}]
        return claim

    def download_input_file(self, execution_id, file_id, agent_id, lease):
        assert (execution_id, file_id, agent_id) == ('exec-1', self.file_id, 'agent-1')
        return self.content


def test_real_process_receives_downloaded_file_path_while_snapshot_keeps_reference(tmp_path):
    script = tmp_path / 'main.py'
    script.write_text("import json,os\nfrom pathlib import Path\np=Path(json.load(open(os.environ['RPA_INPUT_FILE']))['excelPath'])\nassert p.is_absolute()\nassert p.read_bytes()==b'validated workbook bytes'\nprint('Excel input opened',flush=True)\n", encoding='utf-8')
    client = FileClient()
    original = {'excelPath': 'rpa-file://' + client.file_id}
    result = LocalAgentRunner(client, DirectPythonEnvironment(tmp_path / 'env')).run_once(
        RunSpec('exec-1', 'agent-1', 'p', 'v', '3.12', 'l', 'a', str(script), original, tmp_path / 'work'))
    assert result['status'] == 'SUCCEEDED'
    assert any(row['message'] == 'Excel input opened' for row in client.logs)
    assert original == {'excelPath': 'rpa-file://' + client.file_id}


@pytest.mark.parametrize('failure', ['hash', 'download'])
def test_bad_input_is_reported_failed_and_business_process_is_not_started(tmp_path, failure):
    class BadClient(FileClient):
        def download_input_file(self, *args):
            if failure == 'download':
                raise RuntimeError('HTTP_502')
            return b'corrupted'
    marker = tmp_path / 'started'
    script = tmp_path / 'main.py'
    script.write_text(f'from pathlib import Path\nPath({str(marker)!r}).touch()\n', encoding='utf-8')
    client = BadClient()
    result = LocalAgentRunner(client, DirectPythonEnvironment(tmp_path / 'env')).run_once(
        RunSpec('exec-1', 'agent-1', 'p', 'v', '3.12', 'l', 'a', str(script), {'excelPath': 'rpa-file://' + client.file_id}, tmp_path / 'work'))
    assert result['status'] == 'FAILED'
    assert result['errorCode'] == ('INPUT_FILE_HASH_MISMATCH' if failure == 'hash' else 'INPUT_FILE_DOWNLOAD_FAILED')
    assert not marker.exists()
    assert client.completed[0]['status'] == 'FAILED'
