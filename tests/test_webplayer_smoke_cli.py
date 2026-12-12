import json
import os
import subprocess
import sys
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[1]


def test_webplayer_smoke_cli_json_mode():
    repo = REPO_ROOT
    # 离线模式: 测试禁打真实 Qobuz API。QDP_WEB_OFFLINE=1 时 _get_client
    # 直接抛 AuthenticationError, 凭据相关端点回 auth_failed 信封并被
    # smoke 标记 skipped; 本地静态资源/版本/DOM 契约仍然全量校验。
    env = dict(os.environ)
    env['QDP_WEB_OFFLINE'] = '1'
    env['PYTHONPATH'] = str(repo) + os.pathsep + env.get('PYTHONPATH', '')
    proc = subprocess.run(
        [sys.executable, 'scripts/webplayer_smoke.py', '--json'],
        cwd=repo,
        capture_output=True,
        text=True,
        check=False,
        env=env,
    )
    assert proc.returncode == 0, proc.stderr or proc.stdout
    payload = json.loads(proc.stdout)
    assert payload['ok'] is True
    assert payload['expected_version']
    labels = [item['label'] for item in payload['results']]
    assert '/app/' in labels
    assert '/__version' in labels
    assert '/api/meta' in labels
    assert '/api/discover-random-albums' in labels
    assert '/api/me' in labels
    indexed = {item['label']: item for item in payload['results']}
    assert indexed['/api/discover-random-albums']['ok'] is True
    assert indexed['/api/me']['ok'] is True
