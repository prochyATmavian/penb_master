"""Interactive operator setup. Run on the PENB server using Nastavit-postu.command."""
from getpass import getpass
import json
import os
from pathlib import Path
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from studio.mail_sender import mailbox, smtp_session


def main():
    directory = Path("/etc/penb-mail")
    directory.mkdir(mode=0o700, exist_ok=True)
    sender = input("E-mail odesílatele PENB master: ").strip()
    mailbox(sender)
    host = input("Název SMTP serveru: ").strip()
    port = input("Port 465 (TLS) nebo 587 (STARTTLS) [587]: ").strip() or "587"
    username = input("Přihlašovací jméno [e-mail odesílatele]: ").strip() or sender
    password = getpass("Heslo pro SMTP (při psaní se nezobrazuje): ")
    config = dict(sender=sender, host=host, port=port, username=username, password=password)
    try:
        with smtp_session(config):
            pass
    except (OSError, ValueError):
        sys.exit("Přihlášení k poště se nezdařilo. Zkontrolujte údaje a port.")
    with tempfile.NamedTemporaryFile(mode="w", dir=directory, delete=False) as file:
        json.dump(config, file)
    os.replace(file.name, directory / "smtp.json")
    print("SMTP přihlášení ověřeno. Fronta začne odesílat schválené registrace automaticky.")


if __name__ == "__main__":
    main()
