"""A pull request's change as lines a finding can point at. No I/O."""

from __future__ import annotations

import re
from bisect import bisect_left
from collections import Counter
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, replace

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


def _shared(old: list[str], new: list[str]) -> Iterator[tuple[int, int, int]]:
    """The runs of lines two texts share: where each starts in the old and in the new one, and how long
    it is. It goes by the lines each text has once, and by both ends, and follows what is the same around
    them. A line it can't place counts as new, so it is reviewed again and never missed. Not `difflib`:
    that takes minutes for some texts, and anyone can put one in a pull request."""

    in_old, in_new = Counter(old), Counter(new)
    once = {line: at for at, line in enumerate(old) if in_old[line] == in_new[line] == 1}
    pairs = [(once[line], at) for at, line in enumerate(new) if line in once]
    # Some may have moved. This keeps the most that are in the same order in both.
    ends: list[int] = []
    last: list[int] = []
    before: list[int | None] = []
    for index, (place, _) in enumerate(pairs):
        length = bisect_left(ends, place)
        before.append(last[length - 1] if length else None)
        ends[length : length + 1] = [place]
        last[length : length + 1] = [index]
    kept = [(len(old), len(new))]
    index = last[-1] if last else None
    while index is not None:
        kept.append(pairs[index])
        index = before[index]
    kept.append((-1, -1))
    old_at = new_at = -1
    for one, other in reversed(kept):
        if one < old_at:
            continue  # It is in the run before.
        start, end = one, one + 1
        apart = other - one
        while start > old_at and start + apart > new_at and old[start - 1] == new[start + apart - 1]:
            start -= 1
        while end < len(old) and end + apart < len(new) and old[end] == new[end + apart]:
            end += 1
        start, end = max(start, 0), min(end, len(old))
        yield start, start + apart, end - start
        old_at, new_at = end, end + apart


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
    old_start = start = 0
    for old_end, end, length in _shared(old, new):
        if old_start < old_end:
            removed.update(old[old_start:old_end])
            # The push may have removed its own earlier line, which the diff no longer shows. What that
            # broke is then on what stands in its place, new or not, or on the lines on both sides.
            beside.update(range(start + 1, end + 1) or (start, start + 1))
        else:
            added.update(range(start + 1, end + 1))
        old_start, start = old_end + length, end + length

    def is_fresh(line: Line) -> bool:
        if line.side == "LEFT":
            return line.text in removed
        return line.number in beside or (line.mark == "+" and line.number in added)

    kept = tuple(hunk for hunk in file.hunks if any(map(is_fresh, hunk)))
    fresh = frozenset(line.label for hunk in kept for line in hunk if is_fresh(line))
    return replace(file, hunks=kept, fresh=fresh)


def _on_one_line(text: str) -> str:
    """A line of code as the model reads it. Git ends a line only at \\n, but a lone \\r in one, say,
    also looks like the end of a line, and what follows it like a line of ours."""

    return " ".join(text.splitlines())


def render(files: Iterable[ChangedFile]) -> str:
    """The change as the model reads it. Every line of code comes after its label and mark, so no
    line of it can pass for a heading or for text of ours. After a push, a * marks what is new."""

    parts = []
    for file in files:
        star = {line.label: "*" for line in file.lines if file.fresh is not None and file.is_fresh(line)}
        hunks = [
            "\n".join(f"{line.label:>6}{star.get(line.label, ' ')}{line.mark} {_on_one_line(line.text)}" for line in hunk)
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
    code = _on_one_line(code).strip()
    same = [line for line in lines if code and _on_one_line(line.text).strip() == code]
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
