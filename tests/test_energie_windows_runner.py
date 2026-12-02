"""Fail closed before the next guest UI mutation on PowerShell errors."""
import importlib.util
from pathlib import Path
from types import SimpleNamespace

import pytest


def runner():
    spec = importlib.util.spec_from_file_location(
        'energie_windows_runner', Path(__file__).parents[1] / 'scripts/energie_windows.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.mark.parametrize('returncode,stderr', [(1, b'guard failed'), (0, b'PowerShell error')])
def test_guest_errors_never_count_as_success(tmp_path, monkeypatch, returncode, stderr):
    module = runner()
    body = tmp_path / 'guard.ps1'
    body.write_text("throw 'guard failed'\nWrite-Output 'mutation must not execute'\n")
    monkeypatch.setattr(module.subprocess, 'run', lambda *a, **kw:
        SimpleNamespace(returncode=returncode, stdout=b'', stderr=stderr))
    with pytest.raises(SystemExit) as error:
        module.run(body, tmp_path / 'evidence')
    assert error.value.code != 0
    assert next((tmp_path / 'evidence').glob('*.stderr.txt')).read_bytes() == stderr


@pytest.mark.parametrize('encoding', ['utf-8', 'utf-8-sig'])
def test_guest_receives_single_command_and_utf8_body(tmp_path, monkeypatch, encoding):
    """The stdin interpreter must not split validation and mutation commands."""
    import base64
    import re
    module = runner()
    body = tmp_path / 'input.ps1'
    original = "Write-Output 'Příčky'\nthrow 'stop'\nWrite-Output 'unreachable'\n"
    body.write_text(original, encoding=encoding)
    def fake_run(args, *, input, **kwargs):
        command = input.decode('utf8')
        assert command.count('\n') == 1
        assert 'try {' in command and 'catch {' in command and 'exit 1' in command
        encoded = re.search(r"FromBase64String\('([^']+)'\)", command).group(1)
        assert base64.b64decode(encoded).decode('utf8') == original
        assert args[-2:] == ['-Command', '-']
        assert not any('ExecutionPolicy' in a for a in args)
        return SimpleNamespace(returncode=0, stdout=b'ok', stderr=b'')
    monkeypatch.setattr(module.subprocess, 'run', fake_run)
    module.run(body, tmp_path / 'evidence')
    assert next((tmp_path / 'evidence').glob('*.body.ps1')).read_bytes() == body.read_bytes()
