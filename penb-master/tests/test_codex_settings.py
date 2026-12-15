from pathlib import Path
from threading import Event
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from studio import extract, penb_codex, records


@pytest.mark.parametrize("kind", ["studio-analysis", "studio-prepare", "studio-working-map"])
def test_connector_uses_fixed_model_for_each_transformation(kind):
    task = dict(id="a"*32, kind=kind, images=[], schema={}, reader="dummy", prompt="Test",
                model="other", reasoning_effort="low")
    with patch.object(penb_codex.subprocess, "Popen") as start:
        def fake_process(cmd, **kwargs):
            assert cmd[cmd.index("--model")+1] == "gpt-6.3-astra"
            assert [v for v in cmd if v.startswith("model_reasoning_effort=")] == ['model_reasoning_effort="high"']
            assert cmd[cmd.index("--sandbox")+1] == "read-only"
            Path(cmd[cmd.index("--output-last-message")+1]).write_text("{}")
            return SimpleNamespace(poll=lambda: 0, returncode=0)

        start.side_effect = fake_process
        assert penb_codex.run_task("codex", task, Event(), loopback_port=8788) == {}
        start.assert_called_once()


def test_page_cache_distinguishes_model_and_effort(tmp_path, monkeypatch):
    monkeypatch.setattr(records, "DATA", tmp_path)
    doc = SimpleNamespace(id="test", evidence=[dict(id="note", sha256="abc")])
    page = dict(asset_id="note", page=1, filename="note.txt", sha256="abc", visual_required=False)
    monkeypatch.setattr(extract, "inventory", lambda doc: [page])
    monkeypatch.setattr(extract, "blocks", lambda *args: (Path("note.txt"), [("Test", [])]))
    monkeypatch.setattr(extract.review, "run", lambda *args: None)
    calls = []

    def generate(job, *args):
        calls.append((job["model"],job["reasoning_effort"]))
        return dict(legible=True, observations=[], technical_notes="Test")

    for model, effort in [("old","low"),("gpt-6.3-astra","low"),("gpt-6.3-astra","high"),("gpt-6.3-astra","high")]:
        extract.run(doc, dict(model=model, reasoning_effort=effort), generate, lambda *args: None)
    assert calls == [("old","low"),("gpt-6.3-astra","low"),("gpt-6.3-astra","high")]
