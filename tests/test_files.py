from datetime import datetime
from pathlib import Path

from assistant.tools.files import FileMatch, disambiguate, find_and_open, search_files, search_user_folders


def _write(path: Path, text: str = "hello") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def test_folder_search_finds_matching_names(tmp_path):
    docs = tmp_path / "Documents"
    _write(docs / "hospital bill.pdf", "bill")
    _write(docs / "notes.txt", "notes")
    matches = search_user_folders("hospital", roots=[docs])
    assert len(matches) == 1
    assert matches[0].name == "hospital bill.pdf"


def test_everything_cli_results_are_used(tmp_path):
    target = _write(tmp_path / "Clinic Letter.docx", "letter")

    def runner(command):
        assert "clinic" in command[-1].lower()
        return str(target)

    matches = search_files("clinic", everything_runner=runner, folder_roots=[tmp_path])
    assert matches
    assert matches[0].path == target


def test_disambiguation_when_multiple_files_match(tmp_path):
    a = FileMatch(path=tmp_path / "bill-jan.pdf", modified=datetime(2026, 1, 2))
    b = FileMatch(path=tmp_path / "bill-feb.pdf", modified=datetime(2026, 2, 3))
    outcome = disambiguate([a, b])
    assert outcome.needs_disambiguation
    assert "bill-jan" in outcome.message
    assert "bill-feb" in outcome.message
    assert "Which one" in outcome.message


def test_single_match_opens_immediately(tmp_path):
    target = _write(tmp_path / "Downloads" / "receipt.pdf")
    opened = []
    outcome = find_and_open(
        "receipt",
        folder_roots=[tmp_path / "Downloads"],
        opener=opened.append,
        windows_search=lambda query, max_results: [],
    )
    assert outcome.opened == target
    assert opened == [str(target)]
    assert not outcome.needs_disambiguation


def test_choice_resolves_disambiguation(tmp_path):
    first = _write(tmp_path / "bill-jan.pdf")
    second = _write(tmp_path / "bill-feb.pdf")
    opened = []
    outcome = find_and_open(
        "bill",
        folder_roots=[tmp_path],
        choice="feb",
        opener=opened.append,
        windows_search=lambda query, max_results: [],
    )
    assert outcome.opened == second
    assert opened == [str(second)]
    assert first.exists()
