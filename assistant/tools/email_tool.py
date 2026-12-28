"""Provider-agnostic multi-account IMAP/SMTP email."""

from __future__ import annotations

import email
import imaplib
import logging
import smtplib
import ssl
from dataclasses import dataclass, field
from email.header import decode_header, make_header
from email.message import EmailMessage
from email.utils import parseaddr
from typing import Any, Callable

from assistant.config import EmailAccountConfig

logger = logging.getLogger("hey_ik.tools.email")

PRESETS: dict[str, dict[str, Any]] = {
    "gmail": {
        "imap_host": "imap.gmail.com",
        "imap_port": 993,
        "smtp_host": "smtp.gmail.com",
        "smtp_port": 587,
        "smtp_starttls": True,
        "smtp_ssl": False,
    },
    "yahoo": {
        "imap_host": "imap.mail.yahoo.com",
        "imap_port": 993,
        "smtp_host": "smtp.mail.yahoo.com",
        "smtp_port": 465,
        "smtp_starttls": False,
        "smtp_ssl": True,
    },
    "outlook": {
        "imap_host": "outlook.office365.com",
        "imap_port": 993,
        "smtp_host": "smtp.office365.com",
        "smtp_port": 587,
        "smtp_starttls": True,
        "smtp_ssl": False,
    },
    "icloud": {
        "imap_host": "imap.mail.me.com",
        "imap_port": 993,
        "smtp_host": "smtp.mail.me.com",
        "smtp_port": 587,
        "smtp_starttls": True,
        "smtp_ssl": False,
    },
}


@dataclass
class ResolvedAccount:
    name: str
    username: str
    password: str
    imap_host: str
    imap_port: int
    smtp_host: str
    smtp_port: int
    smtp_starttls: bool
    smtp_ssl: bool
    from_name: str = ""


@dataclass
class EmailSummary:
    account: str
    uid: str
    sender: str
    subject: str
    date: str = ""
    unread: bool = True
    snippet: str = ""

    def spoken(self) -> str:
        who = self.sender or "someone"
        subject = self.subject or "no subject"
        return f"In {self.account}, {who} wrote about {subject}."


@dataclass
class EmailDraft:
    account: str
    to: str
    subject: str
    body: str
    in_reply_to: str = ""


def resolve_account(config: EmailAccountConfig) -> ResolvedAccount:
    preset = PRESETS.get((config.preset or "").lower(), {})
    return ResolvedAccount(
        name=config.name,
        username=config.resolved_username(),
        password=config.resolved_password(),
        imap_host=config.imap_host or str(preset.get("imap_host", "")),
        imap_port=config.imap_port or int(preset.get("imap_port", 993)),
        smtp_host=config.smtp_host or str(preset.get("smtp_host", "")),
        smtp_port=config.smtp_port or int(preset.get("smtp_port", 587)),
        smtp_starttls=config.smtp_starttls if config.smtp_host else bool(preset.get("smtp_starttls", True)),
        smtp_ssl=config.smtp_ssl if config.smtp_host else bool(preset.get("smtp_ssl", False)),
        from_name=config.from_name,
    )


def decode_mime(value: str | None) -> str:
    if not value:
        return ""
    try:
        return str(make_header(decode_header(value)))
    except Exception:
        return value


def _body_from_message(message: email.message.Message) -> str:
    if message.is_multipart():
        for part in message.walk():
            content_type = part.get_content_type()
            disposition = str(part.get("Content-Disposition") or "")
            if content_type == "text/plain" and "attachment" not in disposition:
                payload = part.get_payload(decode=True) or b""
                charset = part.get_content_charset() or "utf-8"
                return payload.decode(charset, errors="replace")
        return ""
    payload = message.get_payload(decode=True) or b""
    charset = message.get_content_charset() or "utf-8"
    return payload.decode(charset, errors="replace")


class EmailClient:
    def __init__(
        self,
        accounts: list[EmailAccountConfig],
        imap_factory: Callable | None = None,
        smtp_factory: Callable | None = None,
    ) -> None:
        self.accounts = [resolve_account(item) for item in accounts]
        self.imap_factory = imap_factory or imaplib.IMAP4_SSL
        self.smtp_factory = smtp_factory
        self.drafts: dict[str, EmailDraft] = {}

    def configured_accounts(self) -> list[ResolvedAccount]:
        return [account for account in self.accounts if account.username and account.password and account.imap_host]

    def find_account(self, name: str | None) -> list[ResolvedAccount]:
        ready = self.configured_accounts()
        if not name:
            return ready
        needle = name.strip().lower()
        matched = [account for account in ready if needle in account.name.lower() or needle in account.username.lower()]
        return matched

    def _imap(self, account: ResolvedAccount):
        client = self.imap_factory(account.imap_host, account.imap_port)
        client.login(account.username, account.password)
        return client

    def check_unread(self, account_name: str | None = None, limit_per_account: int = 8) -> list[EmailSummary]:
        summaries: list[EmailSummary] = []
        for account in self.find_account(account_name):
            try:
                summaries.extend(self._unread_for_account(account, limit_per_account))
            except Exception as exc:
                logger.warning("Unread check failed for %s: %s", account.name, exc)
                summaries.append(
                    EmailSummary(
                        account=account.name,
                        uid="",
                        sender="",
                        subject=f"I could not open the {account.name} inbox.",
                        unread=False,
                    )
                )
        return summaries

    def _unread_for_account(self, account: ResolvedAccount, limit: int) -> list[EmailSummary]:
        client = self._imap(account)
        try:
            client.select("INBOX", readonly=True)
            status, data = client.search(None, "UNSEEN")
            if status != "OK" or not data or not data[0]:
                return []
            ids = data[0].split()
            ids = ids[-limit:]
            results: list[EmailSummary] = []
            for uid in reversed(ids):
                status, fetched = client.fetch(uid, "(RFC822.HEADER)")
                if status != "OK" or not fetched:
                    continue
                raw = b""
                for item in fetched:
                    if isinstance(item, tuple) and len(item) >= 2:
                        raw = item[1]
                        break
                message = email.message_from_bytes(raw)
                sender_name, sender_addr = parseaddr(decode_mime(message.get("From")))
                results.append(
                    EmailSummary(
                        account=account.name,
                        uid=uid.decode() if isinstance(uid, bytes) else str(uid),
                        sender=sender_name or sender_addr,
                        subject=decode_mime(message.get("Subject")),
                        date=decode_mime(message.get("Date")),
                    )
                )
            return results
        finally:
            try:
                client.logout()
            except Exception:
                pass

    def read_email(self, account_name: str, uid: str) -> str:
        accounts = self.find_account(account_name)
        if not accounts:
            return "That email account is not configured."
        account = accounts[0]
        client = self._imap(account)
        try:
            client.select("INBOX", readonly=True)
            status, fetched = client.fetch(uid, "(RFC822)")
            if status != "OK" or not fetched:
                return "I could not read that email."
            raw = b""
            for item in fetched:
                if isinstance(item, tuple) and len(item) >= 2:
                    raw = item[1]
                    break
            message = email.message_from_bytes(raw)
            sender_name, sender_addr = parseaddr(decode_mime(message.get("From")))
            subject = decode_mime(message.get("Subject"))
            body = _body_from_message(message).strip()
            who = sender_name or sender_addr or "someone"
            return f"From {who} in {account.name}. Subject: {subject}. {body[:1200]}"
        finally:
            try:
                client.logout()
            except Exception:
                pass

    def draft(
        self,
        to: str,
        subject: str,
        body: str,
        account_name: str | None = None,
        in_reply_to: str = "",
    ) -> EmailDraft:
        accounts = self.find_account(account_name)
        if not accounts:
            raise RuntimeError("No email account is configured.")
        account = accounts[0]
        draft = EmailDraft(account=account.name, to=to, subject=subject, body=body, in_reply_to=in_reply_to)
        self.drafts[account.name] = draft
        return draft

    def send_draft(self, account_name: str | None = None, draft: EmailDraft | None = None) -> str:
        if draft is None:
            accounts = self.find_account(account_name)
            if not accounts:
                return "No email account is configured."
            draft = self.drafts.get(accounts[0].name)
        if draft is None:
            return "There is no draft waiting to send."
        accounts = self.find_account(draft.account)
        if not accounts:
            return "That email account is not configured."
        account = accounts[0]
        message = EmailMessage()
        from_header = f"{account.from_name} <{account.username}>" if account.from_name else account.username
        message["From"] = from_header
        message["To"] = draft.to
        message["Subject"] = draft.subject
        if draft.in_reply_to:
            message["In-Reply-To"] = draft.in_reply_to
        message.set_content(draft.body)
        self._smtp_send(account, message)
        self.drafts.pop(account.name, None)
        return f"Sent the email to {draft.to} from {account.name}."

    def _smtp_send(self, account: ResolvedAccount, message: EmailMessage) -> None:
        if self.smtp_factory is not None:
            client = self.smtp_factory(account)
            client.send_message(message)
            try:
                client.quit()
            except Exception:
                pass
            return
        context = ssl.create_default_context()
        if account.smtp_ssl:
            with smtplib.SMTP_SSL(account.smtp_host, account.smtp_port, context=context, timeout=30) as client:
                client.login(account.username, account.password)
                client.send_message(message)
            return
        with smtplib.SMTP(account.smtp_host, account.smtp_port, timeout=30) as client:
            if account.smtp_starttls:
                client.starttls(context=context)
            client.login(account.username, account.password)
            client.send_message(message)


def spoken_unread_summary(items: list[EmailSummary]) -> str:
    real = [item for item in items if item.uid or item.sender]
    problems = [item.subject for item in items if not item.uid and not item.sender]
    if not real and not problems:
        return "You have no unread emails."
    if not real and problems:
        return " ".join(problems)
    count = len(real)
    lead = "You have one unread email." if count == 1 else f"You have {count} unread emails."
    details = " ".join(item.spoken() for item in real[:6])
    extra = (" " + " ".join(problems)) if problems else ""
    return f"{lead} {details}{extra}".strip()
