# /// script
# requires-python = ">=3.10"
# dependencies = ["mcp>=1.2,<2"]
# ///
"""Proton Mail MCP server. Talks to Proton Mail Bridge (local IMAP/SMTP).

Env: PROTON_BRIDGE_USER, PROTON_BRIDGE_PASS (Bridge-generated, not your Proton password).
Optional: PROTON_BRIDGE_HOST (127.0.0.1), PROTON_BRIDGE_IMAP_PORT (1143), PROTON_BRIDGE_SMTP_PORT (1025).
"""
import email
import imaplib
import os
import re
import smtplib
import ssl
import subprocess
from email.header import decode_header, make_header
from email.message import EmailMessage
from email.utils import getaddresses

from mcp.server.fastmcp import FastMCP

mcp = FastMCP("proton-mail")

HOST = os.environ.get("PROTON_BRIDGE_HOST", "127.0.0.1")
IMAP_PORT = int(os.environ.get("PROTON_BRIDGE_IMAP_PORT", "1143"))
SMTP_PORT = int(os.environ.get("PROTON_BRIDGE_SMTP_PORT", "1025"))


def _creds():
    user, pw = os.environ.get("PROTON_BRIDGE_USER"), os.environ.get("PROTON_BRIDGE_PASS")
    if user and not pw:  # macOS Keychain: security add-generic-password -a <user> -s proton-mail-mcp -w
        r = subprocess.run(["security", "find-generic-password", "-a", user, "-s", "proton-mail-mcp", "-w"],
                           capture_output=True, text=True)
        pw = r.stdout.strip() if r.returncode == 0 else None
    if not user or not pw:
        raise RuntimeError("Set PROTON_BRIDGE_USER and PROTON_BRIDGE_PASS (or store the password in Keychain).")
    return user, pw


def _tls():
    # shortcut: Bridge uses a self-signed cert on localhost, so verification is off; only ever point HOST at 127.0.0.1.
    ctx = ssl.create_default_context()
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    return ctx


def _imap(folder: str | None, readonly: bool = True):
    user, pw = _creds()
    c = imaplib.IMAP4(HOST, IMAP_PORT)
    c.starttls(ssl_context=_tls())
    c.login(user, pw)
    if folder:
        c.select(f'"{folder}"', readonly=readonly)
    return c


def _h(v) -> str:
    return str(make_header(decode_header(v or "")))


def _summary(c, uid: bytes) -> str:
    _, d = c.uid("fetch", uid, "(BODY.PEEK[HEADER.FIELDS (FROM SUBJECT DATE)])")
    m = email.message_from_bytes(d[0][1])
    return f"{uid.decode()} | {_h(m['Date'])} | {_h(m['From'])} | {_h(m['Subject'])}"


def _list(c, criteria: tuple, limit: int) -> str:
    _, d = c.uid("search", None, *criteria)
    uids = d[0].split()[-limit:][::-1]
    return "\n".join(_summary(c, u) for u in uids) or "No messages."


@mcp.tool()
def list_messages(folder: str = "INBOX", limit: int = 20, unread_only: bool = False) -> str:
    """Newest messages first: uid | date | from | subject."""
    c = _imap(folder)
    try:
        return _list(c, ("UNSEEN",) if unread_only else ("ALL",), limit)
    finally:
        c.logout()


@mcp.tool()
def search_messages(query: str, folder: str = "INBOX", limit: int = 20) -> str:
    """Search subject/body text (IMAP TEXT search). Newest first."""
    c = _imap(folder)
    try:
        c.literal = query.encode("utf-8")
        return _list(c, ("CHARSET", "UTF-8", "TEXT"), limit)
    finally:
        c.logout()


@mcp.tool()
def read_message(uid: str, folder: str = "INBOX") -> str:
    """Full headers and text body of one message by uid. Does not mark it read."""
    c = _imap(folder)
    try:
        _, d = c.uid("fetch", uid, "(BODY.PEEK[])")
        if not d or d[0] is None:
            return "Message not found."
        m = email.message_from_bytes(d[0][1])
        body, files = "", []
        for p in m.walk():
            if p.get_filename():
                files.append(_h(p.get_filename()))
            elif p.get_content_type() == "text/plain" and not body:
                body = p.get_payload(decode=True).decode(p.get_content_charset() or "utf-8", "replace")
        head = "\n".join(f"{k}: {_h(m[k])}" for k in ("From", "To", "Cc", "Date", "Subject") if m[k])
        return f"{head}\nAttachments: {', '.join(files) or 'none'}\n\n{body or '(no text/plain part)'}"
    finally:
        c.logout()


@mcp.tool()
def send_email(to: list[str], subject: str, body: str, cc: list[str] | None = None) -> str:
    """Send a plain-text email from the Proton account. Irreversible: confirm recipients and text with the user first."""
    msg = EmailMessage()
    msg["From"], msg["To"], msg["Subject"] = _creds()[0], ", ".join(to), subject
    if cc:
        msg["Cc"] = ", ".join(cc)
    msg.set_content(body)
    return _send(msg, to + (cc or []))


def _send(msg: EmailMessage, recipients: list[str]) -> str:
    user, pw = _creds()
    with smtplib.SMTP(HOST, SMTP_PORT) as s:
        s.starttls(context=_tls())
        s.login(user, pw)
        s.send_message(msg, to_addrs=recipients)
    return f"Sent to {', '.join(recipients)}."


@mcp.tool()
def list_folders() -> str:
    """List mailbox folders and labels (names usable as the `folder` argument)."""
    c = _imap(None)
    try:
        _, d = c.list()
        return "\n".join(re.search(rb'"([^"]*)"\s*$|(\S+)\s*$', x).group(0).decode().strip('"') for x in d)
    finally:
        c.logout()


@mcp.tool()
def mark_read(uid: str, folder: str = "INBOX", read: bool = True) -> str:
    """Mark one message read (or unread with read=false)."""
    c = _imap(folder, readonly=False)
    try:
        c.uid("store", uid, "+FLAGS" if read else "-FLAGS", r"(\Seen)")
        return f"Marked {'read' if read else 'unread'}."
    finally:
        c.logout()


@mcp.tool()
def reply(uid: str, body: str, folder: str = "INBOX", reply_all: bool = False) -> str:
    """Reply to a message, keeping the thread. Sends immediately: confirm recipients and text with the user first."""
    c = _imap(folder)
    try:
        _, d = c.uid("fetch", uid, "(BODY.PEEK[HEADER])")
        if not d or d[0] is None:
            return "Message not found."
        o = email.message_from_bytes(d[0][1])
    finally:
        c.logout()
    me = _creds()[0].lower()
    addrs = [a for _, a in getaddresses([o["Reply-To"] or o["From"]] + ([o["To"] or "", o["Cc"] or ""] if reply_all else []))]
    to = list(dict.fromkeys(a for a in addrs if a and a.lower() != me))
    if not to:
        return "No recipient found."
    subj = _h(o["Subject"])
    msg = EmailMessage()
    msg["From"], msg["To"] = _creds()[0], ", ".join(to)
    msg["Subject"] = subj if subj.lower().startswith("re:") else f"Re: {subj}"
    if o["Message-ID"]:
        msg["In-Reply-To"] = o["Message-ID"]
        msg["References"] = f"{o['References'] or ''} {o['Message-ID']}".strip()
    msg.set_content(body)
    return _send(msg, to)


if __name__ == "__main__":
    mcp.run()
