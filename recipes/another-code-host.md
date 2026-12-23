# Use GitLab, Bitbucket or another code host

**Use it when** their code isn't on GitHub.

**Ask first**

- Which host, on its own servers or not, and how does an agent sign in: a project token, an app?
- What are pull requests called there, and can a review have comments on lines, sent all at once?
- Can the host call a web address when something changes, or is looking every 15 minutes enough?

## What stays

`guidance.md`, the prompts, the two sessions, `domain/`, the page, the budget and the approvals. They know lines,
findings and reviews, not GitHub.

## What to replace

| Part | What it does | What yours must do |
| --- | --- | --- |
| `connect` in `integrations/github.py` | Returns a client that signs in | The same. Keys come from the environment |
| `read_files` | The changed files, and what is missing | Return `ChangedFile`s. `parse_patch` reads any unified diff. `version` must change when the file's content does |
| `read_text` | A file at a commit | The same; None when it isn't there |
| `post_review_once`, `posted_review` | Posts one review, and finds it again by a hidden marker | Find an earlier one first. If the host takes comments one at a time, a stop in the middle must not double them: mark each |
| `_changed`, `outsiders`, `ask`, `_is_wanted` in `operations/watchers.py` | Open pull requests, newest change first, and who is from outside | The same, with the same fields in what they use: number, title, address, newest commit, draft, author, time of change, and whether the author is one of the team |
| `read_pull` in `operations/review.py` | The state of one pull request | Return title, body, author, address, state, draft and newest commit. A small dataclass of yours will do |
| `receive_events` | GitHub's events on Cayu Cloud | Leave out `on_connection_event` and rely on the schedule. Keep `register_task_type` |
| `tools/read_code.py` | Wraps Cayu's GitHub reader | A tool that calls your `read_text`. Keep that repository and commit come from `ctx.metadata`, and never from the model |
| `inert` in `domain/review.py` | Breaks what GitHub acts on in a comment | Add what your host acts on: GitLab has `!12` for a merge request and `/close` at the start of a line |
| `sample/github.py` | A pretend GitHub | A pretend version of your host, with the few calls you use |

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
