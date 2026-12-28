"""File search via Everything CLI, with Windows Search and user-folder fallback."""

from __future__ import annotations

import logging
import os
import shutil
import subprocess
import sys
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Callable, Iterable

from assistant.tools.documents import DocumentReadError, preview_document, read_document
from assistant.windows_com import com_initialized

logger = logging.getLogger("hey_ik.tools.files")


@dataclass
class FileMatch:
    path: Path
    modified: datetime | None = None
    size: int = 0

    @property
    def name(self) -> str:
        return self.path.name

    def spoken(self) -> str:
        when = ""
        if self.modified:
            when = f", saved {self.modified.strftime('%B')} {self.modified.day}"
        return f"{self.path.stem}{when}"


@dataclass
class SearchOutcome:
    query: str
    matches: list[FileMatch]
    opened: Path | None = None
    needs_disambiguation: bool = False
    message: str = ""


def _stat_match(path: Path) -> FileMatch:
    try:
        info = path.stat()
        return FileMatch(path=path, modified=datetime.fromtimestamp(info.st_mtime), size=info.st_size)
    except OSError:
        return FileMatch(path=path)


def find_everything_cli(configured: str = "es.exe") -> Path | None:
    candidates = []
    if configured:
        candidates.append(Path(configured))
    which = shutil.which(configured) or shutil.which("es.exe") or shutil.which("es")
    if which:
        candidates.append(Path(which))
    program_files = [
        os.environ.get("ProgramFiles", r"C:\Program Files"),
        os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)"),
        os.environ.get("LOCALAPPDATA", ""),
    ]
    for root in program_files:
        if root:
            candidates.append(Path(root) / "Everything" / "es.exe")
            candidates.append(Path(root) / "voidtools" / "Everything" / "es.exe")
    for path in candidates:
        if path.is_file():
            return path
    return None


def search_everything(query: str, cli: Path, max_results: int = 12, runner: Callable | None = None) -> list[FileMatch]:
    command = [str(cli), "-n", str(max_results), query]
    try:
        if runner is not None:
            output = runner(command)
        else:
            completed = subprocess.run(command, capture_output=True, text=True, timeout=8, check=False)
            output = completed.stdout
    except Exception as exc:
        logger.info("Everything CLI failed: %s", exc)
        return []
    matches: list[FileMatch] = []
    for line in str(output).splitlines():
        line = line.strip().strip('"')
        if not line:
            continue
        path = Path(line)
        if path.exists():
            matches.append(_stat_match(path))
        else:
            matches.append(FileMatch(path=path))
        if len(matches) >= max_results:
            break
    return matches


def search_windows_index(query: str, max_results: int = 12) -> list[FileMatch]:
    if not sys.platform.startswith("win"):
        return []
    try:
        import win32com.client  # type: ignore

        with com_initialized():
            connection = win32com.client.Dispatch("ADODB.Connection")
            recordset = win32com.client.Dispatch("ADODB.Recordset")
            connection.Open("Provider=Search.CollatorDSO;Extended Properties='Application=Windows';")
            safe = query.replace("'", "''")
            sql = (
                "SELECT TOP {limit} System.ItemPathDisplay FROM SYSTEMINDEX "
                "WHERE System.FileName LIKE '%{query}%' OR CONTAINS(System.FileName, '\"{query}\"')"
            ).format(limit=max_results, query=safe)
            recordset.Open(sql, connection)
            matches: list[FileMatch] = []
            while not recordset.EOF and len(matches) < max_results:
                value = recordset.Fields.Item("System.ItemPathDisplay").Value
                if value:
                    matches.append(_stat_match(Path(str(value))))
                recordset.MoveNext()
            recordset.Close()
            connection.Close()
            return matches
    except Exception as exc:
        logger.info("Windows Search fallback failed: %s", exc)
        return []


def _user_folder(name: str) -> Path:
    home = Path.home()
    mapping = {
        "Desktop": home / "Desktop",
        "Documents": home / "Documents",
        "Downloads": home / "Downloads",
        "Pictures": home / "Pictures",
    }
    return mapping.get(name, home / name)


def search_user_folders(
    query: str,
    folders: Iterable[str] | None = None,
    max_results: int = 12,
    roots: Iterable[Path] | None = None,
) -> list[FileMatch]:
    needle = query.lower().strip()
    search_roots = list(roots) if roots is not None else [_user_folder(name) for name in (folders or [])]
    matches: list[FileMatch] = []
    for root in search_roots:
        if not root.exists():
            continue
        try:
            for dirpath, dirnames, filenames in os.walk(root):
                dirnames[:] = [d for d in dirnames if not d.startswith(".")]
                for filename in filenames:
                    if needle in filename.lower():
                        matches.append(_stat_match(Path(dirpath) / filename))
                        if len(matches) >= max_results:
                            return _rank(matches, needle)
        except Exception as exc:
            logger.debug("Folder scan failed for %s: %s", root, exc)
    return _rank(matches, needle)


def _rank(matches: list[FileMatch], needle: str) -> list[FileMatch]:
    def score(item: FileMatch) -> tuple:
        name = item.path.name.lower()
        exact = 0 if name == needle or item.path.stem.lower() == needle else 1
        starts = 0 if name.startswith(needle) else 1
        mtime = -(item.modified.timestamp() if item.modified else 0)
        return (exact, starts, mtime)

    unique: dict[str, FileMatch] = {}
    for match in matches:
        unique[str(match.path).lower()] = match
    return sorted(unique.values(), key=score)


def search_files(
    query: str,
    settings=None,
    everything_runner: Callable | None = None,
    folder_roots: Iterable[Path] | None = None,
    windows_search: Callable | None = None,
) -> list[FileMatch]:
    query = (query or "").strip()
    if not query:
        return []
    max_results = 12
    folders = ["Desktop", "Documents", "Downloads", "Pictures"]
    cli_name = "es.exe"
    if settings is not None:
        max_results = int(settings.get("files", "max_results", default=12) or 12)
        folders = list(settings.get("files", "search_folders", default=folders) or folders)
        cli_name = str(settings.get("files", "everything_cli", default="es.exe"))

    cli = find_everything_cli(cli_name)
    if cli is not None or everything_runner is not None:
        matches = search_everything(query, cli or Path(cli_name), max_results=max_results, runner=everything_runner)
        if matches:
            return _rank(matches, query.lower())[:max_results]

    searcher = windows_search or search_windows_index
    indexed = searcher(query, max_results)
    if indexed:
        return _rank(indexed, query.lower())[:max_results]

    return search_user_folders(query, folders=folders, max_results=max_results, roots=folder_roots)


def disambiguate(matches: list[FileMatch]) -> SearchOutcome:
    if not matches:
        return SearchOutcome(query="", matches=[], message="I could not find a file with that name.")
    if len(matches) == 1:
        return SearchOutcome(query="", matches=matches, message=f"I found {matches[0].spoken()}.")
    close = matches[:3]
    names = "; ".join(item.spoken() for item in close)
    extra = "" if len(matches) <= 3 else f" There are {len(matches)} matches in total."
    return SearchOutcome(
        query="",
        matches=matches,
        needs_disambiguation=True,
        message=f"I found more than one file. {names}.{extra} Which one should I open?",
    )


def open_file(path: str | Path, opener: Callable | None = None) -> str:
    file_path = Path(path)
    if not file_path.exists():
        return f"I could not find {file_path.name}."
    try:
        if opener is not None:
            opener(str(file_path))
        elif sys.platform.startswith("win"):
            os.startfile(str(file_path))  # type: ignore[attr-defined]
        else:
            subprocess.Popen(["xdg-open", str(file_path)])
        return f"Opening {file_path.stem}."
    except Exception as exc:
        logger.warning("Open file failed: %s", exc)
        return f"I could not open {file_path.name}."


def find_and_open(
    query: str,
    settings=None,
    choice: str | None = None,
    opener: Callable | None = None,
    **search_kwargs,
) -> SearchOutcome:
    matches = search_files(query, settings=settings, **search_kwargs)
    outcome = disambiguate(matches)
    outcome.query = query
    if choice:
        chosen = _choose(matches, choice)
        if chosen is None:
            outcome.message = "I could not tell which file you meant. Please say the name again."
            outcome.needs_disambiguation = True
            return outcome
        outcome.opened = chosen.path
        outcome.needs_disambiguation = False
        outcome.message = open_file(chosen.path, opener=opener)
        return outcome
    if len(matches) == 1:
        outcome.opened = matches[0].path
        outcome.message = open_file(matches[0].path, opener=opener)
        outcome.needs_disambiguation = False
    return outcome


def _choose(matches: list[FileMatch], choice: str) -> FileMatch | None:
    needle = choice.strip().lower()
    if needle.isdigit():
        index = int(needle) - 1
        if 0 <= index < len(matches):
            return matches[index]
    for match in matches:
        if needle in match.name.lower() or needle in match.path.stem.lower():
            return match
    ordinals = {"first": 0, "second": 1, "third": 2, "1": 0, "2": 1, "3": 2}
    if needle in ordinals and ordinals[needle] < len(matches):
        return matches[ordinals[needle]]
    return None


def read_aloud_or_summarize(path: str | Path, mode: str = "summary") -> str:
    try:
        if mode == "full":
            return read_document(path)
        return preview_document(path)
    except DocumentReadError as exc:
        return str(exc)


def delete_file(path: str | Path) -> str:
    file_path = Path(path)
    if not file_path.exists():
        return f"I could not find {file_path.name}."
    try:
        file_path.unlink()
        return f"Deleted {file_path.stem}."
    except Exception as exc:
        logger.warning("Delete failed: %s", exc)
        return f"I could not delete {file_path.name}."
