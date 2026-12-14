import json
from unittest.mock import MagicMock, patch

import pytest

from studio import accounts, approval_mail, mail_sender
from studio.engine import store
from test_pilot import demo, report
from test_portal import auth, client


@pytest.mark.parametrize("kind,subject", [("bug", "chyba"), ("idea", "podnět")])
def test_alert_is_queued_once_and_only_sends_link_to_operator(client, monkeypatch, tmp_path, kind, subject):
    if kind == "bug":
        demo(client)
    else:
        auth(client)
    response = report(client, kind=kind)
    assert response.status_code == 201
    number = response.json()["id"]
    accounts.init()
    path = tmp_path / "mailer.sock"
    path.touch()
    monkeypatch.setenv("PENB_MAIL_SOCKET", str(path))
    monkeypatch.setenv("PENB_FEEDBACK_TO", "operator@example.invalid")
    with patch.object(approval_mail.socket, "socket") as sock:
        channel = sock.return_value.__enter__.return_value
        channel.makefile.return_value.__enter__.return_value.readline.return_value = b"sent\n"
        assert approval_mail.flush_one()
        assert not approval_mail.flush_one()
        payload = json.loads(channel.sendall.call_args.args[0])
        assert payload == ["", payload[1], kind, str(number)]
    smtp = MagicMock()
    config = dict(sender=mail_sender.SENDER, host="smtp.example.invalid", port=465,
                  username=mail_sender.SENDER, password="test")
    with patch.object(mail_sender.smtplib, "SMTP_SSL", return_value=smtp):
        mail_sender.send(config, *payload)
        assert smtp.send_message.call_args.kwargs == {
            "from_addr": mail_sender.SENDER, "to_addrs": ["operator@example.invalid"]}
        mail = smtp.send_message.call_args.args[0]
        assert mail["To"].addresses[0].addr_spec == "operator@example.invalid"
        assert subject in mail["Subject"] and f"#{number}" in mail["Subject"]
        assert not list(mail.iter_attachments())
        for fmt in ("plain", "html"):
            body = mail.get_body((fmt,)).get_content()
            assert f"https://penb.sunio.cz/?prehled=hlaseni#hlaseni-{number}" in body
            assert "Problém s formulářem" not in body and "TypeError" not in body
        with pytest.raises(ValueError):
            mail_sender.send(config, "other@example.invalid", *payload[1:])
        with pytest.raises(ValueError):
            mail_sender.send(config, *payload[:3], "42\nBcc: other@example.invalid")
        monkeypatch.delenv("PENB_FEEDBACK_TO")
        with pytest.raises(ValueError):
            mail_sender.send(config, *payload)
        assert smtp.send_message.call_count == 1


def test_feedback_alert_recovers_from_mail_failure_without_resubmitting(client):
    auth(client)
    number = report(client).json()["id"]
    with patch.object(approval_mail, "deliver", side_effect=["failed", "sent"]) as send:
        assert approval_mail.flush_one()
        assert not approval_mail.flush_one()
        with store.connect() as db:
            row = db.execute("SELECT * FROM feedback_mail").fetchone()
            assert row["attempts"] == 1 and row["state"] == "queued"
            db.execute("UPDATE feedback_mail SET next_try=0")
        assert approval_mail.flush_one()
        assert send.call_args_list[0] == send.call_args_list[1]
        assert client.post(f"/auth/feedback/{number}", json={"status": "done"}).is_success
        assert not approval_mail.flush_one()
    assert len(client.get("/auth/feedback").json()) == 1


def test_no_mail_for_old_reports_invalid_submissions_or_reviews(client):
    assert report(client).status_code == 401
    demo(client)
    assert report(client, image=b"invalid").status_code == 422
    fields = {"kind": "review", "rating": "no", "page": "PENB", "version": "2026.12.14"}
    assert client.post("/auth/feedback", files={k: (None, v) for k, v in fields.items()}).status_code == 201
    with store.connect() as db:
        db.execute("""INSERT INTO feedback(created,kind,description,page,version,diagnostics)
                      VALUES (?,'bug','Dřívější hlášení','Podklady','1','[]')""", (store.now(),))
    accounts.init()
    with patch.object(approval_mail, "deliver") as send:
        assert not approval_mail.flush_one()
        send.assert_not_called()
