"""What a person sees before they approve: the exact review, not only the tool's name."""

import os
import secrets
from pathlib import Path

from cayu.approvals import HumanReviewPolicy, ToolArgumentReview

from configuration.settings import (
    configured_data_volume,
    configured_public_authority_alias_codec,
)

SHOWN = {"post_review": ("repository", "number", "commit", "body", "comments")}


def build_review_policy() -> HumanReviewPolicy:
    """Cayu Cloud gives the key that ties an approval to what was shown. Elsewhere the project
    keeps one of its own in `data/`, which the web page and the worker share."""

    if configured_public_authority_alias_codec() is not None:
        return ToolArgumentReview(SHOWN)
    return ToolArgumentReview(SHOWN, binding_key=_local_key())


def _local_key() -> bytes:
    path = (configured_data_volume() or Path(__file__).parents[1] / "data") / "review.key"
    path.parent.mkdir(parents=True, exist_ok=True)
    if not path.exists():
        # Written whole under another name first: the page and the worker may start together.
        mine = path.with_name(f"review.key.{os.getpid()}")
        mine.write_bytes(secrets.token_bytes(32))
        mine.chmod(0o600)
        try:
            os.link(mine, path)
        except FileExistsError:
            pass
        mine.unlink()
    return path.read_bytes()
