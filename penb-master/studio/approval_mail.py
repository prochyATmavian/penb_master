"""Durable approval outbox. The portal has no direct internet or SMTP credential access."""
import asyncio
import json
import os
import secrets
import socket
import sqlite3
import time

from .engine import store


def enqueue(db, uid):
    db.execute("INSERT INTO approval_mail(uid, delivery_id) VALUES (?,?)", (uid, secrets.token_hex(16)))


def deliver(address, delivery_id):
    path = os.getenv("PENB_MAIL_SOCKET")
    if not path or not os.path.exists(path):
        return "unconfigured"
    try:
        with socket.socket(socket.AF_UNIX) as channel:
            channel.settimeout(45)
            channel.connect(path)
            channel.sendall(json.dumps([address, delivery_id]).encode() + b"\n")
            with channel.makefile("rb") as stream:
                result = stream.readline(32).strip()
            if result in (b"sent", b"unconfigured", b"failed"):
                return result.decode()
    except OSError:
        pass
    return "failed"


def flush_one():
    # One process holds the portal lock. Claim before network I/O and recover interrupted attempts.
    with store.connect() as db:
        db.execute("BEGIN IMMEDIATE")
        row = db.execute("""SELECT m.uid, a.login, m.delivery_id, m.attempts
                          FROM approval_mail m JOIN accounts a ON a.id=m.uid
                          WHERE m.state IN ('queued','sending','unconfigured') AND m.next_try<=?
                          AND a.status='active' ORDER BY m.next_try, m.uid LIMIT 1""", (time.time(),)).fetchone()
        if not row:
            return False
        db.execute("UPDATE approval_mail SET state='sending', next_try=? WHERE uid=?", (time.time()+120, row["uid"]))
    state = deliver(row["login"], row["delivery_id"])
    attempts = row["attempts"] + int(state != "unconfigured")
    delay = 60
    if state == "failed" and attempts < 5:
        state = "queued"
        delay = 60 * 2 ** (attempts - 1)
    with store.connect() as db:
        db.execute("UPDATE approval_mail SET state=?, attempts=?, next_try=? WHERE uid=?",
                   (state, attempts, time.time()+delay, row["uid"]))
    return True


async def run():
    while True:
        try:
            work = await asyncio.to_thread(flush_one)
        except sqlite3.Error:
            work = False
        await asyncio.sleep(1 if work else 10)
