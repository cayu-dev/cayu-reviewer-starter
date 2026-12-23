# Use GitLab, Bitbucket or another code host

**Use it when** their code isn't on GitHub.

**Ask first**

- Which host, on its own servers or not, and how does an agent sign in: a project token, an app?
- What are pull requests called there, and can a review have comments on lines, sent all at once?
- Can the host call a web address when something changes, or is looking every 15 minutes enough?

## What stays

`guidance.md`, the prompts, the two sessions, the page, the budget and the approvals. They know lines, findings and
reviews, not GitHub. `domain/` stays too, except for what the table and "Where a comment goes" say.

## What to replace

| Part | What it does | What yours must do |
| --- | --- | --- |
| `connect` in `integrations/github.py` | Returns a client that signs in | The same. Keys come from the environment |
| `read_files` | The changed files, and what is missing | Return `ChangedFile`s. `parse_patch` reads the hunks of one file, from its first `@@` on. When the host sends one diff for all files, split it at each `diff --git` line first, or the next file's header becomes a removed line. A file whose lines the host left out has `unread` set. `version` must change when the file's content does |
| `read_text` | A file at a commit | The same; None when it isn't there |
| `post_review_once`, `posted_review` | Posts one review, and finds it again by a hidden marker | Find an earlier one first. If the host takes comments one at a time, a stop in the middle must not double them: mark each. Look on a real page whether the marker is hidden there |
| `_changed`, `outsiders`, `ask`, `_is_wanted` in `operations/watchers.py` | Open pull requests, newest change first, and who is from outside | The same, with the same fields in what they use: number, title, address, newest commit, draft, author, time of change, and whether the author is one of the team |
| `read_pull` in `operations/review.py` | The state of one pull request | Return title, body, author, address, state, draft and newest commit. A small dataclass of yours will do |
| `receive_events` | GitHub's events on Cayu Cloud | Leave out `on_connection_event` and rely on the schedule. Keep `register_task_type` |
| `tools/read_code.py` | Wraps Cayu's GitHub reader | A tool that calls your `read_text`. Keep that repository and commit come from `ctx.metadata`, and never from the model |
| `inert` in `domain/review.py` | Breaks what GitHub acts on in a comment | Add what your host acts on: GitLab has `!12` for a merge request and `/close` at the start of a line |
| `sample/github.py` | A pretend GitHub | A pretend version of your host, with the few calls you use |

## Where a comment goes

A finding has a `side` and one `number`: the old one of a removed line (`LEFT`), the new one of any other (`RIGHT`).

**GitLab** wants more ([its documentation](https://docs.gitlab.com/api/discussions/)): both paths, three commits, and for
a line that didn't change, both numbers. A finding can be on such a line, beside one that was removed. In
`domain/change.py`, give `Line` one more field after `text`:

```python
    #: The old number too, of a line that didn't change.
    old: int | None = None
```

and in `parse_patch`, the last `Line` becomes `Line("RIGHT", new, row[0], row[1:], old if row[0] == " " else None)`.
When you post, read the merge request's versions, then the one whose `head_commit_sha` is the commit under review
(`/projects/:id/merge_requests/:iid/versions/:version_id`), and make each `position` from it:

```python
def position(version: dict[str, Any], path: str, side: str, number: int) -> dict[str, Any]:
    """Where GitLab puts a comment, from the version of the merge request that was reviewed."""

    change = next(change for change in version["diffs"] if change["new_path"] == path)
    lines = (line for hunk in parse_patch(change["diff"]) for line in hunk)
    line = next(line for line in lines if (line.side, line.number) == (side, number))
    numbers = {"old_line": number} if side == "LEFT" else {"new_line": number}
    if line.old is not None:
        numbers["old_line"] = line.old
    return {
        "position_type": "text",
        "base_sha": version["base_commit_sha"],
        "start_sha": version["start_commit_sha"],
        "head_sha": version["head_commit_sha"],
        "old_path": change["old_path"],
        "new_path": change["new_path"],
        **numbers,
    }
```

Test it with a line of each kind:

```python
def test_gitlab_gets_both_numbers_of_a_line_that_did_not_change():
    commits = {"base_commit_sha": "b", "start_commit_sha": "s", "head_commit_sha": "h"}
    diff = "@@ -5,3 +7,3 @@\n kept\n-gone\n+came\n last"
    version = {**commits, "diffs": [{"old_path": "a.py", "new_path": "b.py", "diff": diff}]}

    def numbers(side, number):
        where = position(version, "b.py", side, number)
        assert (where["old_path"], where["new_path"], where["head_sha"]) == ("a.py", "b.py", "h")
        return where.get("old_line"), where.get("new_line")

    assert numbers("RIGHT", 7) == (5, 7) and numbers("RIGHT", 9) == (7, 9)
    assert numbers("LEFT", 6) == (6, None) and numbers("RIGHT", 8) == (None, 8)
```

**Bitbucket Cloud** takes `inline` with a `path` and the line's number: `from` for a removed line and `to` for any other.
Its Markdown [doesn't take HTML](https://support.atlassian.com/bitbucket-cloud/docs/markup-comments/), so expect the
hidden marker to show as text. End the comment with a short line people may read, such as `Review of abcdef1`, and find an
earlier one by that line and its author.

None of this was tried on a real account of either.

## Order of work

1. The pretend host first, with the made-up shop in it.
2. Reading, until `python -m sample.example` records the same two findings.
3. Posting, with a test that posts twice and finds one review.
4. Looking for changes.
5. Take out what is GitHub's: the files, `GITHUB_` in `.env.example`, and the parts of the README.

`tests/test_untrusted.py` is the test that matters most. Rewrite its setup for the new host, and keep every check at
its end.

## Check with the real one

Ask before you connect it. Begin with a token that can only read, on one test repository, and compare the lines the
agent sees with the page of the merge request. Then let it post one review there.
