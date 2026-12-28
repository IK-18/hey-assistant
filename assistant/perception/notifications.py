"""Windows 10/11 notification reader.

Tries WinRT UserNotificationListener first. If that is unavailable or
denied (common for unpackaged apps on Windows 10), copies
%LOCALAPPDATA%\\Microsoft\\Windows\\Notifications\\wpndatabase.db
read-only and parses toast XML. Never raises to the caller.
"""

from __future__ import annotations

import logging
import os
import re
import shutil
import sqlite3
import tempfile
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path

from assistant.windows_com import com_initialized

logger = logging.getLogger("hey_ik.perception.notifications")

FILETIME_EPOCH = datetime(1601, 1, 1, tzinfo=timezone.utc)


@dataclass
class AppNotification:
    app: str
    title: str
    body: str
    arrived_at: datetime | None = None
    source: str = ""

    def spoken(self) -> str:
        who = self.app or "An app"
        if self.title and self.body:
            return f"{who}: {self.title}. {self.body}"
        if self.title:
            return f"{who}: {self.title}"
        if self.body:
            return f"{who}: {self.body}"
        return f"{who} sent a notification."


def filetime_to_datetime(value: int | float | None) -> datetime | None:
    if not value:
        return None
    try:
        ticks = int(value)
        return FILETIME_EPOCH + timedelta(microseconds=ticks / 10)
    except Exception:
        return None


def parse_toast_xml(payload: str | bytes | None) -> tuple[str, str]:
    if payload is None:
        return "", ""
    if isinstance(payload, bytes):
        try:
            text = payload.decode("utf-8", errors="replace")
        except Exception:
            text = payload.decode("utf-16", errors="replace")
    else:
        text = str(payload)
    text = text.strip()
    if not text:
        return "", ""
    try:
        root = ET.fromstring(text)
    except ET.ParseError:
        stripped = re.sub(r"<[^>]+>", " ", text)
        stripped = re.sub(r"\s+", " ", stripped).strip()
        return stripped[:80], stripped[80:240]

    texts: list[str] = []
    for node in root.iter():
        tag = node.tag.split("}")[-1].lower()
        if tag == "text" and (node.text or "").strip():
            placement = (node.attrib.get("placement") or "").lower()
            if placement == "attribution":
                continue
            texts.append(node.text.strip())
    if not texts:
        return "", ""
    title = texts[0]
    body = " ".join(texts[1:]).strip()
    return title, body


def friendly_app_name(primary_id: str) -> str:
    raw = (primary_id or "").strip()
    if not raw:
        return "Unknown app"
    if "!" in raw:
        family, _, app_id = raw.partition("!")
        raw = family if app_id.lower() in {"app", "application"} else (app_id or family)
    raw = raw.replace(".EXE", "").replace(".exe", "")
    if "\\" in raw:
        raw = raw.split("\\")[-1]
    known = {
        "whatsapp": "WhatsApp",
        "microsoft.office.outlook": "Outlook",
        "outlook": "Outlook",
        "chrome": "Chrome",
        "msedge": "Edge",
        "yourphone": "Phone Link",
        "microsoft.todos": "To Do",
    }
    lowered = raw.lower()
    for key, label in known.items():
        if key in lowered:
            return label
    return raw


def default_wpn_database_path() -> Path | None:
    local = os.environ.get("LOCALAPPDATA")
    if not local:
        return None
    return Path(local) / "Microsoft" / "Windows" / "Notifications" / "wpndatabase.db"


def _copy_database_readonly(source: Path) -> Path:
    tmp_dir = Path(tempfile.mkdtemp(prefix="heyik-wpn-"))
    dest = tmp_dir / "wpndatabase.db"
    shutil.copy2(source, dest)
    for suffix in ("-wal", "-shm"):
        extra = Path(str(source) + suffix)
        if extra.exists():
            try:
                shutil.copy2(extra, Path(str(dest) + suffix))
            except Exception:
                pass
    return dest


def parse_wpn_database(db_path: Path, limit: int = 12) -> list[AppNotification]:
    notifications: list[AppNotification] = []
    connection = sqlite3.connect(f"file:{db_path.as_posix()}?mode=ro", uri=True)
    try:
        connection.row_factory = sqlite3.Row
        tables = {
            row[0]
            for row in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")
        }
        if "Notification" not in tables:
            return []
        handler_map: dict[int, str] = {}
        if "NotificationHandler" in tables:
            for row in connection.execute("SELECT RecordId, PrimaryId FROM NotificationHandler"):
                handler_map[int(row["RecordId"])] = str(row["PrimaryId"] or "")
        columns = {row[1] for row in connection.execute("PRAGMA table_info(Notification)")}
        type_filter = "WHERE Type LIKE 'toast%'" if "Type" in columns else ""
        order = "ORDER BY ArrivalTime DESC" if "ArrivalTime" in columns else ""
        query = f"SELECT * FROM Notification {type_filter} {order} LIMIT ?"
        for row in connection.execute(query, (limit,)):
            payload = row["Payload"] if "Payload" in row.keys() else None
            title, body = parse_toast_xml(payload)
            handler_id = int(row["HandlerId"]) if "HandlerId" in row.keys() and row["HandlerId"] is not None else -1
            app = friendly_app_name(handler_map.get(handler_id, ""))
            arrived = filetime_to_datetime(row["ArrivalTime"]) if "ArrivalTime" in row.keys() else None
            if not title and not body:
                continue
            notifications.append(
                AppNotification(app=app, title=title, body=body, arrived_at=arrived, source="wpndatabase")
            )
    finally:
        connection.close()
    return notifications


def read_notifications_from_db(db_path: Path | None = None, limit: int = 12) -> list[AppNotification]:
    source = db_path or default_wpn_database_path()
    if source is None or not source.exists():
        return []
    copied = None
    try:
        copied = _copy_database_readonly(source)
        return parse_wpn_database(copied, limit=limit)
    except Exception as exc:
        logger.info("Notification database fallback failed: %s", exc)
        return []
    finally:
        if copied is not None:
            try:
                shutil.rmtree(copied.parent, ignore_errors=True)
            except Exception:
                pass


def _read_winrt_notifications(limit: int = 12) -> list[AppNotification]:
    try:
        import asyncio

        from winsdk.windows.ui.notifications.management import (
            UserNotificationListener,
            UserNotificationListenerAccessStatus,
        )
    except Exception as exc:
        logger.info("WinRT notification APIs unavailable: %s", exc)
        return []

    async def _load() -> list[AppNotification]:
        listener = UserNotificationListener.current
        status = await listener.request_access_async()
        allowed = status == UserNotificationListenerAccessStatus.ALLOWED or str(status).endswith("Allowed")
        if not allowed:
            logger.info("Notification access not granted (%s).", status)
            return []
        raw = await listener.get_notifications_async(1)
        items: list[AppNotification] = []
        for notification in raw:
            try:
                app_name = notification.app_info.display_info.display_name
            except Exception:
                app_name = "Unknown app"
            title = ""
            body = ""
            try:
                bindings = notification.notification.visual.bindings
                texts: list[str] = []
                for binding in bindings:
                    for element in binding.get_text_elements():
                        if element.text:
                            texts.append(element.text)
                if texts:
                    title = texts[0]
                    body = " ".join(texts[1:])
            except Exception:
                pass
            items.append(AppNotification(app=app_name, title=title, body=body, source="winrt"))
            if len(items) >= limit:
                break
        return items

    try:
        with com_initialized():
            try:
                return asyncio.run(_load())
            except RuntimeError:
                # Already inside an event loop (rare for the tray app).
                loop = asyncio.new_event_loop()
                try:
                    return loop.run_until_complete(_load())
                finally:
                    loop.close()
    except Exception as exc:
        logger.info("WinRT notification read failed: %s", exc)
        return []


def get_recent_notifications(
    limit: int = 12,
    winrt_reader=None,
    db_path: Path | None = None,
) -> list[AppNotification]:
    """Best-effort recent toasts. Always returns a list, never crashes."""
    try:
        reader = winrt_reader or _read_winrt_notifications
        items = reader(limit)
        if items:
            return items[:limit]
    except Exception as exc:
        logger.info("Primary notification reader failed: %s", exc)
    try:
        return read_notifications_from_db(db_path=db_path, limit=limit)
    except Exception as exc:
        logger.info("Notification fallback failed: %s", exc)
        return []


def summarize_notifications(items: list[AppNotification], limit: int = 6) -> str:
    if not items:
        return "You have no recent notifications."
    lines = [item.spoken() for item in items[:limit]]
    count = len(items)
    lead = "You have one recent notification." if count == 1 else f"You have {count} recent notifications."
    return lead + " " + " ".join(lines)
