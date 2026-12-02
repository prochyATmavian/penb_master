"""Deterministic CUA-adapter tests; not a live DEKSOFT E2E proof."""
from pathlib import Path
import shutil
import subprocess

import pytest


def test_cua_executor_contract_mutations():
    node = shutil.which("node")
    if node is None:
        pytest.skip("Node.js is needed for the isolated CUA adapter tests")
    root = Path(__file__).resolve().parents[1]
    result = subprocess.run(
        [node, "--test", "integrations/deksoft/test_cua_executor.cjs"],
        cwd=root, text=True, capture_output=True, timeout=30,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "# fail 0" in result.stdout
