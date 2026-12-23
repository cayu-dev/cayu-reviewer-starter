"""A pull request's change as lines a finding can point at. No I/O."""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass, replace
from difflib import SequenceMatcher

_HUNK = re.compile(r"@@ -(\d+)(?:,\d+)? \+(\d+)(?:,\d+)? @@")


@dataclass(frozen=True)
class Line:
    """One line of a diff. GitHub takes a comment on a removed line on the LEFT side, by its old
    number, and on any other line on the RIGHT, by its new one."""

    side: str
    number: int
    mark: str
    text: str

    @property
    def label(self) -> str:
        return f"{self.side[0]}{self.number}"


@dataclass(frozen=True)
class ChangedFile:
    path: str
    status: str
    #: Names the file's content after the change, so the next review knows whether it changed again.
    version: str
    hunks: tuple[tuple[Line, ...], ...] = ()
    #: Why its lines can't be shown, when they can't.
    unread: str | None = None
    #: The labels of the lines that changed since the last review; None when all of it is new.
    #: The lines around them are shown too, but a finding can't be on those.
    fresh: frozenset[str] | None = None

    def is_fresh(self, line: Line) -> bool:
        return self.fresh is None or line.label in self.fresh

    @property
    def lines(self) -> tuple[Line, ...]:
        return tuple(line for hunk in self.hunks for line in hunk)


def parse_file(item: dict) -> ChangedFile:
    """A file as GitHub lists it in a pull request."""

    path, status = item["filename"], item.get("status") or "modified"
    version = f"{status}:{item.get('sha') or ''}"
    patch = item.get("patch")
    if patch is not None:
        return ChangedFile(path, status, version, parse_patch(patch))
    if status == "renamed" and item.get("changes") == 0:
        return ChangedFile(path, status, version)  # Only its name changed.
    # GitHub counts 0 changes for a binary file too, so that can't say nothing changed.
    return ChangedFile(
        path, status, version, unread="GitHub shows no lines for it: binary, empty or too large"
    )


def parse_patch(patch: str) -> tuple[tuple[Line, ...], ...]:
    hunks: list[list[Line]] = []
    old = new = 0
    for row in patch.split("\n"):
        # Only a header starts with @@: every line of code has a mark before it.
        if header := _HUNK.match(row):
            old, new = int(header[1]), int(header[2])
            hunks.append([])
        elif not hunks or row[:1] not in ("+", "-", " "):
            continue  # "\ No newline at end of file"
        elif row[0] == "-":
            hunks[-1].append(Line("LEFT", old, "-", row[1:]))
            old += 1
        else:
            hunks[-1].append(Line("RIGHT", new, row[0], row[1:]))
            old += row[0] == " "
            new += 1
    return tuple(tuple(hunk) for hunk in hunks)


def changed_since(file: ChangedFile, before: str | None, now: str | None) -> ChangedFile:
    """`file` with only the hunks that changed between two contents of it: what the last review saw
    and what is there now, and which of their lines did. Text that came in with the base branch
    isn't the pull request's own, so it doesn't count."""

    if before is None or now is None:
        return file
    old, new = before.split("\n"), now.split("\n")
    added: set[int] = set()
    beside: set[int] = set()
    removed: set[str] = set()
    for tag, old_start, old_end, start, end in SequenceMatcher(None, old, new, autojunk=False).get_opcodes():
        if tag == "equal":
            continue
        added |= set(range(start + 1, end + 1))
        removed |= set(old[old_start:old_end])
        # The push may have removed its own earlier line, which the diff no longer shows. What that
        # broke is then on what stands in its place, new or not, or on the lines on both sides.
        if tag == "delete":
            beside |= {start, start + 1}
        elif tag == "replace":
            beside |= set(range(start + 1, end + 1))

    def is_fresh(line: Line) -> bool:
        if line.side == "LEFT":
            return line.text in removed
        return line.number in beside or (line.mark == "+" and line.number in added)

    kept = tuple(hunk for hunk in file.hunks if any(map(is_fresh, hunk)))
    fresh = frozenset(line.label for hunk in kept for line in hunk if is_fresh(line))
    return replace(file, hunks=kept, fresh=fresh)


def render(files: Iterable[ChangedFile]) -> str:
    """The change as the model reads it. Every line of code comes after its label and mark, so no
    line of it can pass for a heading or for text of ours. After a push, a * marks what is new."""

    parts = []
    for file in files:
        star = {line.label: "*" for line in file.lines if file.fresh is not None and file.is_fresh(line)}
        hunks = [
            "\n".join(f"{line.label:>6}{star.get(line.label, ' ')}{line.mark} {line.text}" for line in hunk)
            for hunk in file.hunks
        ]
        parts.append(f"File {file.path!r} ({file.status})\n" + "\n   ...\n".join(hunks))
    return "\n\n".join(parts)


def locate(files: Iterable[ChangedFile], path: str, label: str, code: str) -> Line | None:
    """The line a finding is on. Models miscount, so the line's own text decides, and its number
    only between lines with the same text. None when the change has no such line, since GitHub
    refuses a whole review for one comment outside the diff, or when the line isn't new."""

    file = next((file for file in files if file.path == path), None)
    if file is None:
        return None
    lines = file.lines
    labelled = next((line for line in lines if line.label == label.strip()), None)
    same = [line for line in lines if code.strip() and line.text.strip() == code.strip()]
    if labelled not in same and same:
        side = "LEFT" if label.strip()[:1].upper() == "L" else "RIGHT"
        wanted = int(label.strip()[1:]) if label.strip()[1:].isdecimal() else 0
        labelled = min(
            same,
            key=lambda line: (not file.is_fresh(line), line.side != side, abs(line.number - wanted)),
        )
    return labelled if labelled and file.is_fresh(labelled) else None


def surroundings(file: ChangedFile, line: Line) -> tuple[list[str], bool]:
    """The lines just around a line, and whether another line of the change reads the same. They
    tell two places with the same code apart, and stay the same when both move."""

    hunk = next(hunk for hunk in file.hunks if line in hunk)
    side = [other for other in hunk if other.mark == " " or (other.mark == "-") == (line.side == "LEFT")]
    at = side.index(line)
    near = [other.text.strip() for other in (*side[max(0, at - 3) : at], *side[at + 1 : at + 2])]
    same = [
        other for other in file.lines if other.side == line.side and other.text.strip() == line.text.strip()
    ]
    return near, len(same) > 1
