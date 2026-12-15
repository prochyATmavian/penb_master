"""Isolated operator process, activated by a group-restricted systemd Unix socket."""
import contextlib
import fcntl
import os
import re
import sqlite3
import sys
from pathlib import Path
from functools import partial

from . import penb_codex


def reserve_call(state, limit):
    """Count every attempt, including when there is no shared ceiling."""
    with sqlite3.connect(state / "usage.sqlite3", timeout=15) as db:
        db.execute("""CREATE TABLE IF NOT EXISTS usage(month TEXT PRIMARY KEY, calls INTEGER NOT NULL)""")
        db.execute("BEGIN IMMEDIATE")
        db.execute("INSERT OR IGNORE INTO usage VALUES(strftime('%Y-%m','now'), 0)")
        taken = db.execute("""UPDATE usage SET calls=calls+1
            WHERE month=strftime('%Y-%m','now') AND (? IS NULL OR calls<?)""", (limit, limit)).rowcount
        if not taken:
            raise penb_codex.MonthlyLimitReached("Serverový Codex dosáhl měsíčního limitu spuštění.")


def execute(exe, task, cancelled, *, port=8788):
    state = Path(os.environ["STATE_DIRECTORY"])
    setting = os.environ["PENB_OWNER_MONTHLY_CALLS"]
    limit = None if setting == "unlimited" else int(setting)
    with (state / "execution.lock").open("a") as lock:
        while not cancelled.is_set():
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                cancelled.wait(0.25)
        if cancelled.is_set():
            raise RuntimeError("Zpracování bylo zastaveno.")
        reserve_call(state, limit)
        return penb_codex.run_task(exe, task, cancelled, loopback_port=port)


def main():
    code = sys.stdin.buffer.readline(17)
    if not re.fullmatch(rb"[A-F0-9]{7}-[A-F0-9]{7}\n", code):
        return
    channel = sys.stdout

    def ready():
        channel.write("ready\n")
        channel.flush()

    # Project names, pairing details and model diagnostics never go to the journal.
    with open(os.devnull, "w") as quiet, contextlib.redirect_stdout(quiet):
        try:
            port = int(os.getenv("PENB_OWNER_PORT", "8788"))
            penb_codex.connect(code.decode().strip(), on_ready=ready, execute=partial(execute, port=port),
                               workers=1, idle_seconds=180, loopback_port=port)
        except (penb_codex.AccessError, OSError):
            pass


if __name__ == "__main__":
    main()
