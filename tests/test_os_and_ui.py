from assistant.perception.screen import Screenshot, downscale_image
from assistant.perception.ui_tree import ControlInfo, WindowSnapshot, find_control_by_name, read_active_window
from assistant.tools.desktop_interact import click_control, click_coordinates
from assistant.tools.os_control import open_app, resolve_app, scroll, set_volume, switch_window
from PIL import Image


def test_resolve_common_app_aliases():
    assert resolve_app("Google Chrome") == "chrome"
    assert resolve_app("calculator") == "calc.exe"
    assert resolve_app("WhatsApp") == "whatsapp:"


def test_open_app_uses_injected_launcher():
    launched = []
    message = open_app("notepad", launcher=launched.append)
    assert launched == ["notepad.exe"]
    assert "Opening" in message


def test_window_and_volume_actors():
    assert "Chrome" in switch_window("Chrome", actor=lambda action, title: f"Switched to {title}.")
    assert scroll("down", actor=lambda direction: f"Scrolled {direction}.") == "Scrolled down."
    assert set_volume("mute", actor=lambda action: "Muted.") == "Muted."


def test_ui_tree_reader_and_named_click():
    snapshot = WindowSnapshot(
        title="Settings",
        controls=[ControlInfo(name="Display", control_type="ButtonControl"), ControlInfo(name="Sound", control_type="ButtonControl")],
    )
    found = find_control_by_name("display", snapshot)
    assert found is not None
    assert read_active_window(walker=lambda: snapshot).title == "Settings"
    clicked = []
    result = click_control("Display", actor=lambda action, name: clicked.append(name) or f"Clicked {name}.")
    assert result == "Clicked Display."
    coords = click_coordinates(10, 20, actor=lambda action, x, y: f"{x},{y}")
    assert coords == "10,20"


def test_screenshot_downscale_max_1280():
    image = Image.new("RGB", (2000, 1000), color=(10, 20, 30))
    scaled = downscale_image(image, max_width=1280)
    assert scaled.width == 1280
    assert scaled.height == 640
    shot = Screenshot(png_bytes=b"abc", width=10, height=10, original_width=10, original_height=10)
    assert shot.as_base64()
