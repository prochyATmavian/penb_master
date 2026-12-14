"""Socket-activated SMTP sender. Its only operation is a fixed approval message."""
from contextlib import contextmanager
from email.errors import HeaderParseError
from email.headerregistry import Address
from email.message import EmailMessage
from email.utils import formatdate
import json
import os
from pathlib import Path
import re
import smtplib
import ssl
import sys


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


def send(config, recipient, delivery_id):
    mail = message(config["sender"], recipient, delivery_id)
    with smtp_session(config) as connection:
        connection.send_message(mail, from_addr=config["sender"], to_addrs=[recipient])


if __name__ == "__main__":
    try:
        recipient, delivery_id = json.loads(sys.stdin.buffer.readline(2048))
        path = Path(os.environ["CREDENTIALS_DIRECTORY"]) / "penb-smtp"
        config = json.loads(path.read_text())
        if config:
            send(config, recipient, delivery_id)
            print("sent")
        else:
            print("unconfigured")
    except (OSError, smtplib.SMTPException, ValueError, TypeError, KeyError):
        print("failed")
