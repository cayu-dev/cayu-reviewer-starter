"""What a review says, and whether a finding was made before. No I/O."""

from __future__ import annotations

import re
from collections.abc import Iterable
from typing import Any

from cayu.connectors.github import plain_text

#: The longest comment GitHub accepts, in characters.
GITHUB_COMMENT_LIMIT = 65_536
#: The last line of every review. Readers should know that no person wrote it.
CLOSING = "This is an automated review, and it can be wrong."
#: What a finding is. A small remark on a line doesn't hide a bug found on it later.
KINDS = ("bug", "remark")
#: What the model says about a finding, each a text, beside its kind.
FINDING = ("path", "line", "code", "title", "why", "how")
#: What a saved review holds. One with other parts was made before the agent changed.
_REVIEW = {"commit", "since", "nothing_new", "findings", "dropped", "gaps", "errors", "counts_on", "files", "to_post"}
_PLACED = {"kind", *FINDING, "side", "number", "near", "reason"}
#: The comment names this many files left out for one reason; beyond that it counts them. The page names all.
_NAMED = 3
_GAP = "\u200b"
#: What GitHub, or a bot reading GitHub, would act on: each is broken by a character that shows
#: nothing.
_ACTIVE = (
    # &#64; is an @ again once it is shown, and so on. First, since the others look for the characters.
    (re.compile(r"&(?=#?\w+;)"), "&" + _GAP),
    # `plain_text` takes this out, which could join what stands on both sides of it.
    (re.compile(r"--(?=>)"), "--" + _GAP),
    (re.compile(r"(?<=:)(?=//)"), _GAP),  # A link, or an image's address.
    (re.compile(r"\bwww(?=\.)", re.I), "www" + _GAP),
    (re.compile(r"(?<=\])(?=[(\[:])"), _GAP),
    (re.compile(r"<(?=[A-Za-z/!?])"), "<" + _GAP),  # HTML.
    (re.compile(r"#(?=\d)"), "#" + _GAP),  # A reference, which shows on the other issue too.
    (re.compile(r"\bGH-(?=\d)", re.I), "GH-" + _GAP),
    (re.compile(r"^(\s*)/(?=\w)", re.M), r"\1" + _GAP + "/"),  # A bot's command, such as /approve.
    (re.compile(r"([`~]{3,}[ \t]*)suggestion", re.I), r"\1text"),  # A one-click commit.
)


def saved_review(result: dict[str, Any] | None) -> dict[str, Any] | None:
    """The review in a task's result. One whose shape isn't today's counts as none."""

    review = (result or {}).get("review")
    if not isinstance(review, dict) or review.keys() != _REVIEW:
        return None
    return review if all(finding.keys() == _PLACED for finding in review["findings"]) else None


def was_reported(finding: dict[str, Any], known: Iterable[dict[str, Any]], *, repeats: bool) -> bool:
    """Whether an earlier review had a finding of this kind on this line, wherever the line has
    moved. When the same code `repeats` in the file, only the same surroundings make it the same place."""

    return any(
        old["path"] == finding["path"]
        and old["kind"] == finding["kind"]
        and old["code"].strip() == finding["code"].strip()
        and (not repeats or old["near"] == finding["near"])
        for old in known
    )


def inert(text: str) -> str:
    """Text a model wrote after reading a stranger's code, safe to post: it links nowhere, loads
    no image, leaves no reference on another issue and gives no bot a command. `plain_text`, on
    the whole comment, then takes out its mentions and hidden comments."""

    text = "\n".join(text.splitlines())  # GitHub starts a new line at a lone \r too.
    for pattern, instead in _ACTIVE:
        text = pattern.sub(instead, text)
    return text


def _short(gaps: list[str]) -> list[str]:
    """Fifty images left out for one reason are one line, not fifty."""

    reasons = [gap.rpartition(" (")[2].rstrip(")") for gap in gaps]
    short = []
    for gap, reason in zip(gaps, reasons, strict=True):
        many = reasons.count(reason)
        said = gap if many <= _NAMED else f"{many} files ({reason})"
        if said not in short:
            short.append(said)
    return short


def headline(review: dict[str, Any]) -> str:
    """What came out, for every place that says it. Never "no problems" alone when a part wasn't covered."""

    found = len(review["findings"])
    said = {0: "no problems", 1: "1 problem"}.get(found, f"{found} problems") + " found"
    where = f"the changes since {review['since'][:7]}" if review["since"] else "this change"
    said = f"incomplete, {said} so far in {where}" if review["gaps"] else f"{said} in {where}"
    return said[0].upper() + said[1:]


def compose(review: dict[str, Any]) -> dict[str, Any]:
    """The body and line comments of the one review posted for a commit."""

    findings = review["findings"]
    said = headline(review) + {0: ".", 1: ", on its line below."}.get(len(findings), ", each on its line below.")
    if review["gaps"]:
        said += " Not covered: " + "; ".join(inert(gap) for gap in _short(review["gaps"])) + "."
    said += f"\n\n{CLOSING}"
    comments = []
    for finding in findings:
        title, why, how = (inert(finding[part]) for part in ("title", "why", "how"))
        body = f"**{title}**\n\n{why}\n\nHow to see it: {how}"
        comments.append(
            {
                "path": finding["path"],
                "side": finding["side"],
                "line": finding["number"],
                "body": plain_text(body, limit=GITHUB_COMMENT_LIMIT),
            }
        )
    return {"body": plain_text(said, limit=GITHUB_COMMENT_LIMIT), "comments": comments}
