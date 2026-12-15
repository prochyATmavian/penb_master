"""Durable approval and feedback outbox. The portal has no direct internet or SMTP credential access."""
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


def enqueue_feedback(db, report_id):
    db.execute("INSERT INTO feedback_mail(feedback_id,delivery_id) VALUES (?,?)",
               (report_id, secrets.token_hex(16)))


def claim_feedback(db, now):
    # Send the type and number only. The mail service selects the recipient locally.
    row = db.execute("""SELECT f.id AS feedback_id,f.kind,m.delivery_id,m.attempts
                        FROM feedback_mail m JOIN feedback f ON f.id=m.feedback_id
                        WHERE m.state IN ('queued','sending','unconfigured') AND m.next_try<=?
                        AND f.kind IN ('bug','idea') ORDER BY m.next_try,m.feedback_id LIMIT 1""",
                     (now,)).fetchone()
    if row:
        db.execute("UPDATE feedback_mail SET state='sending', next_try=? WHERE feedback_id=?",
                   (now + 120, row["feedback_id"]))
    return row


def deliver(address, delivery_id, kind="approve", code=""):
    path = os.getenv("PENB_MAIL_SOCKET")
    if not path or not os.path.exists(path):
        return "unconfigured"
    try:
        with socket.socket(socket.AF_UNIX) as channel:
            channel.settimeout(45)
            channel.connect(path)
            channel.sendall(json.dumps([address, delivery_id, kind, code]).encode() + b"\n")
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
        if row:
            db.execute("UPDATE approval_mail SET state='sending', next_try=? WHERE uid=?", (time.time()+120, row["uid"]))
            table = "approval_mail"
        else:
            row = claim_feedback(db, time.time())
            table = "feedback_mail"
    if not row:
        return False
    key = row["delivery_id"]
    if table == "feedback_mail":
        state = deliver("", key, row["kind"], str(row["feedback_id"]))
    else:
        state = deliver(row["login"], key)
    attempts = row["attempts"] + int(state != "unconfigured")
    delay = 60
    if state == "failed" and attempts < 5:
        state = "queued"
        delay = 60 * 2 ** (attempts - 1)
    with store.connect() as db:
        db.execute(f"UPDATE {table} SET state=?, attempts=?, next_try=? WHERE delivery_id=?",
                   (state, attempts, time.time() + delay, key))
        if table == "approval_mail" and state == "sent":
            db.execute("UPDATE approval_mail SET sent_at=? WHERE delivery_id=?", (store.now(), key))
    return True


async def run():
    while True:
        try:
            work = await asyncio.to_thread(flush_one)
        except sqlite3.Error:
            work = False
        await asyncio.sleep(1 if work else 3)
