from assistant.agent.orchestrator import Orchestrator
from assistant.agent.safety import PrivacyContext, SafetyGate
from assistant.config import EmailAccountConfig, Settings
from assistant.perception.ui_tree import WindowSnapshot
from assistant.tools.email_tool import EmailClient
from assistant.tools.registry import ToolRuntime
from assistant.tools.whatsapp_tool import WhatsAppHelper


class FakeLLM:
    def __init__(self, script):
        self.script = list(script)
        self.calls = []

    def complete(self, messages, tools=None, image_data_url=None):
        self.calls.append({"messages": messages, "tools": tools, "image": image_data_url})
        if not self.script:
            return {"content": "Okay.", "tool_calls": []}
        return self.script.pop(0)


class FakeSMTP:
    def __init__(self):
        self.sent = []

    def send_message(self, message):
        self.sent.append(message)

    def quit(self):
        return None


def _settings() -> Settings:
    return Settings()


def test_orchestrator_runs_tool_then_speaks():
    spoken = []
    llm = FakeLLM(
        [
            {"content": "", "tool_calls": [{"id": "1", "name": "get_notifications", "arguments": {}}]},
            {"content": "You have no recent notifications.", "tool_calls": []},
        ]
    )
    runtime = ToolRuntime(_settings())
    orch = Orchestrator(
        _settings(),
        runtime=runtime,
        llm=llm,
        window_reader=lambda: WindowSnapshot(title="Chrome"),
        notification_reader=lambda: [],
        screenshotter=lambda: (_ for _ in ()).throw(RuntimeError("no screen")),
    )
    reply = orch.handle("Do I have any notifications?", speak=spoken.append, listen=lambda: "")
    assert "no recent notifications" in reply.lower()
    assert spoken[-1] == reply


def test_orchestrator_confirmation_gate_blocks_send_without_yes(monkeypatch):
    monkeypatch.setenv("GMAIL_ADDRESS", "dad@gmail.com")
    monkeypatch.setenv("GMAIL_APP_PASSWORD", "secret")
    smtp = FakeSMTP()
    email = EmailClient(
        [EmailAccountConfig(name="Gmail", preset="gmail", username_env="GMAIL_ADDRESS", password_env="GMAIL_APP_PASSWORD")],
        smtp_factory=lambda account: smtp,
    )
    email.draft(to="ik@example.com", subject="Hi", body="Calling at 6", account_name="Gmail")
    runtime = ToolRuntime(_settings(), email_client=email)
    llm = FakeLLM(
        [
            {"content": "", "tool_calls": [{"id": "1", "name": "send_email", "arguments": {"account": "Gmail"}}]},
            {"content": "I did not send it.", "tool_calls": []},
        ]
    )
    spoken = []
    orch = Orchestrator(
        _settings(),
        runtime=runtime,
        llm=llm,
        window_reader=lambda: WindowSnapshot(title="Mail"),
        notification_reader=lambda: [],
    )
    orch.handle("Send that email", speak=spoken.append, listen=lambda: "no thanks")
    assert smtp.sent == []
    assert any("ik@example.com" in line for line in spoken)


def test_orchestrator_sends_after_explicit_yes(monkeypatch):
    monkeypatch.setenv("GMAIL_ADDRESS", "dad@gmail.com")
    monkeypatch.setenv("GMAIL_APP_PASSWORD", "secret")
    smtp = FakeSMTP()
    email = EmailClient(
        [EmailAccountConfig(name="Gmail", preset="gmail", username_env="GMAIL_ADDRESS", password_env="GMAIL_APP_PASSWORD")],
        smtp_factory=lambda account: smtp,
    )
    email.draft(to="ik@example.com", subject="Hi", body="Calling at 6", account_name="Gmail")
    runtime = ToolRuntime(_settings(), email_client=email)
    llm = FakeLLM(
        [
            {"content": "", "tool_calls": [{"id": "1", "name": "send_email", "arguments": {}}]},
            {"content": "I sent the email to IK.", "tool_calls": []},
        ]
    )
    orch = Orchestrator(
        _settings(),
        runtime=runtime,
        llm=llm,
        window_reader=lambda: WindowSnapshot(title="Mail"),
        notification_reader=lambda: [],
    )
    reply = orch.handle("Send it", speak=lambda text: None, listen=lambda: "yes")
    assert smtp.sent
    assert "sent" in reply.lower()


def test_orchestrator_privacy_blocks_screen_tool():
    spoken = []
    llm = FakeLLM(
        [
            {"content": "", "tool_calls": [{"id": "1", "name": "get_screen_summary", "arguments": {}}]},
            {"content": "I cannot look at that screen.", "tool_calls": []},
        ]
    )
    settings = _settings()
    safety = SafetyGate(
        blocklist=settings.privacy_blocklist,
        pause_message=settings.privacy_pause_message,
        context_provider=lambda: PrivacyContext(window_title="Chase Bank"),
    )
    orch = Orchestrator(
        settings,
        runtime=ToolRuntime(settings),
        llm=llm,
        safety=safety,
        window_reader=lambda: WindowSnapshot(title="Chase Bank"),
        notification_reader=lambda: [],
        screenshotter=lambda: (_ for _ in ()).throw(AssertionError("screenshot should not run")),
    )
    orch.handle("What's on my screen?", speak=spoken.append, listen=lambda: "")
    assert any("privacy" in line.lower() for line in spoken)


def test_whatsapp_send_requires_confirmation():
    actions = []
    helper = WhatsAppHelper(
        notification_reader=lambda: [],
        window_reader=lambda: WindowSnapshot(title="WhatsApp"),
        ui_actor=lambda action, payload=None: actions.append((action, payload)) or "ok",
    )
    helper.draft = helper.draft_reply("IK", "On my way")
    runtime = ToolRuntime(_settings(), whatsapp=helper)
    llm = FakeLLM(
        [
            {"content": "", "tool_calls": [{"id": "1", "name": "send_whatsapp", "arguments": {}}]},
            {"content": "Cancelled.", "tool_calls": []},
        ]
    )
    spoken = []
    orch = Orchestrator(
        _settings(),
        runtime=runtime,
        llm=llm,
        window_reader=lambda: WindowSnapshot(title="WhatsApp"),
        notification_reader=lambda: [],
    )
    orch.handle("Send the WhatsApp", speak=spoken.append, listen=lambda: "wait")
    assert not any(action == "send" for action, _ in actions)
    assert any("On my way" in line for line in spoken)
