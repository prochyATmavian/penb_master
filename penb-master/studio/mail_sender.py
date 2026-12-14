"""Socket-activated SMTP sender. Approval messages and feedback notifications."""
from contextlib import contextmanager
from email.errors import HeaderParseError
from email.headerregistry import Address
from email.message import EmailMessage
from email.utils import formatdate
from html import escape
import json
import os
from pathlib import Path
import re
import smtplib
import ssl
import sys


SENDER = "info@penb.sunio.cz"
SITE = "https://penb.sunio.cz/"
FEEDBACK_KINDS = ("bug", "idea")


def mailbox(value):
    if len(value) > 254 or not re.fullmatch(r"[^\s,;<>@]+@[^\s,;<>@]+\.[^\s,;<>@]+", value) or not value.isascii():
        raise ValueError("Invalid address")
    try:
        return Address(addr_spec=value)
    except (HeaderParseError, ValueError, IndexError) as error:
        raise ValueError("Invalid address") from error


def message(sender, recipient, delivery_id):
    if not re.fullmatch("[0-9a-f]{32}", delivery_id):
        raise ValueError("Invalid delivery id")
    source = mailbox(sender)
    mail = EmailMessage()
    mail["From"] = Address("PENB master", source.username, source.domain)
    mail["To"] = mailbox(recipient)
    mail["Subject"] = "Registrace do PENB master byla schválena"
    mail["Date"] = formatdate(localtime=False)
    mail["Message-ID"] = f"<{delivery_id}@{source.domain}>"
    mail.set_content("""Dobrý den,

děkujeme za registraci do PENB master. Váš účet jsme schválili a můžete se přihlásit na https://penb.sunio.cz/ pomocí e-mailu a hesla z registrace.

Právě testujete beta verzi. Budeme rádi, když nám dáte vědět, co funguje dobře, kde jste se zasekli nebo co vám při přípravě PENB chybí.

Vpravo dole v aplikaci zvolte „Nahlásit chybu“. Můžete popsat chybu nebo poslat námět na zlepšení a přiložit snímek obrazovky. Díky vaší zpětné vazbě dokážeme nástroj dál zlepšovat.

Děkujeme za pomoc s testováním.

Tým PENB master
""")
    return mail


def template(kind, code):
    if kind in FEEDBACK_KINDS and re.fullmatch(r"[1-9][0-9]{0,18}", code):
        label = "Nově nahlášená chyba" if kind == "bug" else "Nový podnět"
        detail = "novou chybu" if kind == "bug" else "nový podnět ke zlepšení"
        return f"PENB master – {label} #{code}", [
            f"v administraci PENB master najdete {detail} č. {code}.",
            "Po přihlášení jako správce si můžete přečíst popis, prohlédnout případný snímek a změnit stav hlášení.",
            f"{SITE}?prehled=hlaseni#hlaseni-{code}",
        ]
    raise ValueError("Invalid feedback message")


def feedback_message(sender, recipient, delivery_id, kind, code):
    if not re.fullmatch("[0-9a-f]{32}", delivery_id):
        raise ValueError("Invalid delivery id")
    if kind in FEEDBACK_KINDS:
        if recipient != "":
            raise ValueError("Feedback recipient cannot be supplied by the portal")
        recipient = os.environ.get("PENB_FEEDBACK_TO", "")
    title, paragraphs = template(kind, code)
    source = mailbox(sender)
    mail = EmailMessage()
    mail["From"] = Address("PENB master", source.username, source.domain)
    mail["To"] = mailbox(recipient)
    mail["Subject"] = title
    mail["Date"] = formatdate(localtime=False)
    mail["Message-ID"] = f"<{delivery_id}@{source.domain}>"
    paragraphs = ["Dobrý den,", *paragraphs, "Tým PENB master"]
    mail.set_content("\n\n".join(paragraphs))

    # Match the PENB wordmark and palette in frontend/style.css.
    body = []
    for line in paragraphs:
        if line.startswith(SITE):
            label = "Otevřít hlášení"
            body.append(f'<p style="margin:22px 0"><a href="{escape(line)}" style="display:inline-block;'
                        'padding:12px 18px;background:#1552bd;color:#ffffff;text-decoration:none;'
                        f'border-radius:9px">{label}</a></p>')
        else:
            body.append(f'<p style="margin:0 0 16px">{escape(line)}</p>')
    mail.add_alternative(f"""<!doctype html>
<html lang="cs"><body style="margin:0;background:#edf1f6;font-family:Inter,Aptos,Arial,sans-serif;color:#354456">
<div style="max-width:560px;margin:0 auto;padding:28px 16px">
<div style="border:1px solid #dce1e8;background:#ffffff;padding:24px;border-radius:14px;line-height:1.5">
<div style="color:#162231;font-size:23px;letter-spacing:-1px;margin-bottom:22px"><strong>PENB</strong>
<span style="color:#1552bd;font-weight:500">master</span></div>
<h1 style="font-size:22px;line-height:1.25;color:#162231;margin:0 0 20px">{escape(title)}</h1>
{''.join(body)}
</div></div></body></html>""", subtype="html")
    return mail


@contextmanager
def smtp_session(config):
    context = ssl.create_default_context()
    host, port = config["host"], int(config["port"])
    if port == 465:
        connection = smtplib.SMTP_SSL(host, port, context=context, timeout=10)
    elif port == 587:
        connection = smtplib.SMTP(host, port, timeout=10)
    else:
        raise ValueError("SMTP port")
    try:
        if port == 587:
            connection.starttls(context=context)
        connection.login(config["username"], config["password"])
        yield connection
    finally:
        connection.close()


def send(config, recipient, delivery_id, kind="approve", code=""):
    if kind == "approve" and not code:
        mail = message(config["sender"], recipient, delivery_id)
    else:
        mail = feedback_message(config["sender"], recipient, delivery_id, kind, code)
    with smtp_session(config) as connection:
        connection.send_message(mail, from_addr=config["sender"], to_addrs=[mail["To"].addresses[0].addr_spec])


if __name__ == "__main__":
    try:
        recipient, delivery_id, kind, code = json.loads(sys.stdin.buffer.readline(2048))
        path = Path(os.environ["CREDENTIALS_DIRECTORY"]) / "penb-smtp"
        config = json.loads(path.read_text())
        if config and (kind not in FEEDBACK_KINDS or os.getenv("PENB_FEEDBACK_TO")):
            send(config, recipient, delivery_id, kind, code)
            print("sent")
        else:
            print("unconfigured")
    except (OSError, smtplib.SMTPException, ValueError, TypeError, KeyError):
        print("failed")
