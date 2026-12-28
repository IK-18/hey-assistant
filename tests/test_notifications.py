import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from assistant.perception.notifications import (
    AppNotification,
    filetime_to_datetime,
    get_recent_notifications,
    parse_toast_xml,
    parse_wpn_database,
    read_notifications_from_db,
    summarize_notifications,
)


TOAST = """
<toast>
  <visual>
    <binding template="ToastGeneric">
      <text>IK</text>
      <text>Are you free this evening?</text>
    </binding>
  </visual>
</toast>
"""


def _filetime(dt: datetime) -> int:
    epoch = datetime(1601, 1, 1, tzinfo=timezone.utc)
    return int((dt - epoch).total_seconds() * 10_000_000)


def _make_db(path: Path) -> None:
    connection = sqlite3.connect(path)
    connection.execute(
        "CREATE TABLE NotificationHandler (RecordId INTEGER PRIMARY KEY, PrimaryId TEXT)"
    )
    connection.execute(
        """
        CREATE TABLE Notification (
            "Order" INTEGER PRIMARY KEY,
            Id INTEGER,
            HandlerId INTEGER,
            Type TEXT,
            Payload TEXT,
            PayloadType TEXT,
            ArrivalTime INTEGER
        )
        """
    )
    connection.execute(
        "INSERT INTO NotificationHandler (RecordId, PrimaryId) VALUES (1, 'WhatsApp.Desktop_123!App')"
    )
    connection.execute(
        """
        INSERT INTO Notification ("Order", Id, HandlerId, Type, Payload, PayloadType, ArrivalTime)
        VALUES (1, 10, 1, 'toast', ?, 'Xml', ?)
        """,
        (TOAST, _filetime(datetime(2026, 12, 1, 18, 0, tzinfo=timezone.utc))),
    )
    connection.commit()
    connection.close()


def test_parse_toast_xml_title_and_body():
    title, body = parse_toast_xml(TOAST)
    assert title == "IK"
    assert "evening" in body


def test_parse_wpn_database(tmp_path):
    db = tmp_path / "wpndatabase.db"
    _make_db(db)
    items = parse_wpn_database(db)
    assert len(items) == 1
    assert items[0].app == "WhatsApp"
    assert items[0].title == "IK"
    assert items[0].arrived_at is not None


def test_readonly_copy_reader(tmp_path):
    db = tmp_path / "wpndatabase.db"
    _make_db(db)
    items = read_notifications_from_db(db)
    assert items[0].body.startswith("Are you free")


def test_winrt_failure_falls_back_to_db(tmp_path):
    db = tmp_path / "wpndatabase.db"
    _make_db(db)

    def broken(_limit):
        raise RuntimeError("no packaged identity")

    items = get_recent_notifications(winrt_reader=broken, db_path=db)
    assert items
    assert items[0].source == "wpndatabase"


def test_empty_state_never_crashes():
    items = get_recent_notifications(winrt_reader=lambda limit: [], db_path=Path("/missing/wpndatabase.db"))
    assert items == []
    assert "no recent notifications" in summarize_notifications(items).lower()


def test_filetime_conversion():
    dt = filetime_to_datetime(_filetime(datetime(2026, 1, 2, 3, 4, 5, tzinfo=timezone.utc)))
    assert dt.year == 2026
    assert dt.month == 1
