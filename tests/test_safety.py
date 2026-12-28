from assistant.agent.safety import (
    PrivacyContext,
    SafetyGate,
    build_confirmation_prompt,
    evaluate_privacy,
    is_explicit_confirmation,
    is_stop_interrupt,
    tool_requires_confirmation,
)


def test_explicit_confirmation_accepts_only_clear_yes():
    assert is_explicit_confirmation("yes")
    assert is_explicit_confirmation("Send it")
    assert is_explicit_confirmation("go ahead")
    assert is_explicit_confirmation("Yes, send it.")
    assert not is_explicit_confirmation("ok")
    assert not is_explicit_confirmation("sure")
    assert not is_explicit_confirmation("maybe")
    assert not is_explicit_confirmation("")
    assert not is_explicit_confirmation("no")
    assert not is_explicit_confirmation("don't send it")


def test_stop_interrupt_phrases():
    assert is_stop_interrupt("Stop")
    assert is_stop_interrupt("quiet")
    assert is_stop_interrupt("please stop")
    assert not is_stop_interrupt("stop the music later")


def test_irreversible_tools_require_confirmation():
    assert tool_requires_confirmation("send_email", {"to": "ada"})
    assert tool_requires_confirmation("send_whatsapp", {})
    assert tool_requires_confirmation("delete_file", {"path": "a.pdf"})
    assert tool_requires_confirmation("submit_form", {})
    assert tool_requires_confirmation("click_control", {"name": "Buy now"})
    assert tool_requires_confirmation("click_control", {"name": "Pay"})
    assert not tool_requires_confirmation("click_control", {"name": "Next"})
    assert not tool_requires_confirmation("check_email", {})


def test_confirmation_gate_sends_only_after_yes():
    spoken = []
    answers = iter(["yes"])
    gate = SafetyGate()
    result = gate.authorize(
        "send_email",
        {"to": "IK", "subject": "Hello", "body": "I will call at 6"},
        speak=spoken.append,
        listen=lambda: next(answers),
    )
    assert result.allowed
    assert any("IK" in line and "call at 6" in line for line in spoken)


def test_confirmation_gate_cancels_on_anything_else():
    spoken = []
    gate = SafetyGate()
    result = gate.authorize(
        "send_whatsapp",
        {"contact": "IK", "message": "On my way"},
        speak=spoken.append,
        listen=lambda: "not now",
    )
    assert not result.allowed
    assert result.cancelled
    assert "cancelled" in result.message.lower()


def test_confirmation_prompt_reads_back_recipient_and_body():
    prompt = build_confirmation_prompt(
        "send_email",
        {"to": "mary@example.com", "subject": "Clinic", "body": "See you Tuesday", "account": "Yahoo"},
    )
    assert "mary@example.com" in prompt
    assert "See you Tuesday" in prompt
    assert "Yahoo" in prompt


def test_privacy_blocklist_banking_and_password_fields():
    blocked = evaluate_privacy(
        PrivacyContext(window_title="Chase Online Banking"),
        blocklist=["bank", "chase", "password"],
    )
    assert blocked.blocked
    password = evaluate_privacy(
        PrivacyContext(window_title="Chrome", focused_control_name="Password", is_password_field=True),
        blocklist=["bank"],
    )
    assert password.blocked
    uac = evaluate_privacy(PrivacyContext(window_title="User Account Control"), blocklist=["bank"])
    assert uac.blocked
    safe = evaluate_privacy(PrivacyContext(window_title="Punch News - Chrome"), blocklist=["bank", "password"])
    assert not safe.blocked


def test_privacy_blocks_screenshot_and_typing_tools():
    spoken = []
    gate = SafetyGate(
        blocklist=["1password"],
        context_provider=lambda: PrivacyContext(window_title="1Password"),
    )
    shot = gate.authorize("get_screen_summary", {}, speak=spoken.append, listen=lambda: "yes")
    typed = gate.authorize("type_text", {"text": "hello"}, speak=spoken.append, listen=lambda: "yes")
    email = gate.authorize("check_email", {}, speak=spoken.append, listen=lambda: "yes")
    assert shot.privacy_blocked
    assert typed.privacy_blocked
    assert email.allowed
    assert any("privacy" in line.lower() for line in spoken)
