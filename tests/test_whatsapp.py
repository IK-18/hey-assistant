from assistant.perception.notifications import AppNotification
from assistant.perception.ui_tree import ControlInfo, WindowSnapshot
from assistant.tools.whatsapp_tool import WhatsAppHelper


def test_whatsapp_unread_from_notifications():
    helper = WhatsAppHelper(
        notification_reader=lambda: [
            AppNotification(app="WhatsApp", title="IK", body="Call me"),
            AppNotification(app="Mail", title="Bank", body="Statement"),
        ],
        window_reader=lambda: WindowSnapshot(title="Chrome"),
    )
    spoken = helper.check_unread()
    assert "WhatsApp" in spoken
    assert "Call me" in spoken
    assert "Statement" not in spoken


def test_whatsapp_draft_uses_ui_actor():
    actions = []

    def actor(action, payload=None):
        actions.append((action, payload))
        return "ok"

    helper = WhatsAppHelper(
        notification_reader=lambda: [],
        window_reader=lambda: WindowSnapshot(
            title="WhatsApp",
            controls=[ControlInfo(name="2 unread messages", control_type="Text")],
        ),
        ui_actor=actor,
    )
    draft = helper.draft_reply("IK", "On my way")
    assert draft.contact == "IK"
    assert ("type", "On my way") in actions
    sent = helper.send_draft()
    assert "Sent" in sent
    assert helper.draft is None
