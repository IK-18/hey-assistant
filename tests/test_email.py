from email.message import EmailMessage

from assistant.config import EmailAccountConfig
from assistant.tools.email_tool import EmailClient, PRESETS, resolve_account, spoken_unread_summary


class FakeIMAP:
    def __init__(self, messages):
        self.messages = messages
        self.logged_in = False

    def login(self, username, password):
        self.logged_in = True
        self.username = username
        return "OK", [b"Logged in"]

    def select(self, mailbox, readonly=False):
        return "OK", [b"1"]

    def search(self, charset, criteria):
        ids = b" ".join(self.messages.keys())
        return "OK", [ids]

    def fetch(self, uid, spec):
        raw = self.messages[uid]
        return "OK", [(uid, raw)]

    def logout(self):
        return "OK", [b"bye"]


class FakeSMTP:
    def __init__(self):
        self.sent = []

    def send_message(self, message):
        self.sent.append(message)

    def quit(self):
        return None


def _header_bytes(sender: str, subject: str) -> bytes:
    message = EmailMessage()
    message["From"] = sender
    message["Subject"] = subject
    message["Date"] = "Mon, 1 Dec 2026 10:00:00 +0000"
    message.set_content("Body text")
    return message.as_bytes()


def test_gmail_and_yahoo_presets():
    gmail = resolve_account(EmailAccountConfig(name="Gmail", preset="gmail", username="a@gmail.com"))
    yahoo = resolve_account(EmailAccountConfig(name="Yahoo", preset="yahoo", username="a@yahoo.com"))
    assert gmail.imap_host == "imap.gmail.com"
    assert gmail.smtp_host == "smtp.gmail.com"
    assert yahoo.imap_host == "imap.mail.yahoo.com"
    assert yahoo.smtp_ssl is True
    assert "outlook" in PRESETS
    custom = resolve_account(
        EmailAccountConfig(
            name="Work",
            username="me@company.com",
            imap_host="imap.company.com",
            smtp_host="smtp.company.com",
            smtp_port=587,
        )
    )
    assert custom.imap_host == "imap.company.com"


def test_unified_unread_check_across_accounts(monkeypatch):
    monkeypatch.setenv("GMAIL_ADDRESS", "dad@gmail.com")
    monkeypatch.setenv("GMAIL_APP_PASSWORD", "gmail-secret")
    monkeypatch.setenv("YAHOO_ADDRESS", "dad@yahoo.com")
    monkeypatch.setenv("YAHOO_APP_PASSWORD", "yahoo-secret")

    stores = {
        "imap.gmail.com": {b"1": _header_bytes("IK <ik@example.com>", "Sunday visit")},
        "imap.mail.yahoo.com": {b"9": _header_bytes("Clinic <clinic@example.com>", "Appointment")},
    }

    def imap_factory(host, port):
        return FakeIMAP(stores[host])

    client = EmailClient(
        [
            EmailAccountConfig(name="Gmail", preset="gmail", username_env="GMAIL_ADDRESS", password_env="GMAIL_APP_PASSWORD"),
            EmailAccountConfig(name="Yahoo", preset="yahoo", username_env="YAHOO_ADDRESS", password_env="YAHOO_APP_PASSWORD"),
        ],
        imap_factory=imap_factory,
    )
    items = client.check_unread()
    accounts = {item.account for item in items}
    assert accounts == {"Gmail", "Yahoo"}
    spoken = spoken_unread_summary(items)
    assert "Gmail" in spoken and "Yahoo" in spoken

    yahoo_only = client.check_unread(account_name="Yahoo")
    assert len(yahoo_only) == 1
    assert yahoo_only[0].account == "Yahoo"


def test_draft_and_send_uses_smtp(monkeypatch):
    monkeypatch.setenv("GMAIL_ADDRESS", "dad@gmail.com")
    monkeypatch.setenv("GMAIL_APP_PASSWORD", "gmail-secret")
    smtp = FakeSMTP()
    client = EmailClient(
        [EmailAccountConfig(name="Gmail", preset="gmail", username_env="GMAIL_ADDRESS", password_env="GMAIL_APP_PASSWORD")],
        smtp_factory=lambda account: smtp,
    )
    draft = client.draft(to="ik@example.com", subject="Call", body="I will call at 6", account_name="Gmail")
    assert draft.to == "ik@example.com"
    result = client.send_draft()
    assert "Sent" in result
    assert smtp.sent
    assert smtp.sent[0]["To"] == "ik@example.com"
    assert "call at 6" in smtp.sent[0].get_content()
