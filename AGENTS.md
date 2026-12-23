# For coding agents

## What this is

A template: a small agent that reviews pull requests, working on a made-up shop. It looks for problems, tries to
disprove each one, and posts what is left once a person approves. Someone copied it to turn it into **their**
reviewer, and your job is to do that with them.

## Make it theirs

The example is a start, not a frame to fit into. Restructure, rename and delete freely. A smaller agent that
fits them is better than this one with more options. Only "Rules to keep" below has to survive.

### 1. Show it first

Run `uv sync` and `uv run cayu serve --identity-proxy --as you --role admin`, open <http://127.0.0.1:8000/> and tell
them in a few sentences what they see: one real bug with its proof, and one false alarm the second look threw out. It
needs no account and no model, and the answers were written by hand. Say so. (With `--dev` nobody is signed in, so
nobody can approve.) Then open `guidance.md` with them: that is what they will change most.

### 2. Look up what you can

Before you ask, read what they give you access to: the README of the repository to review, `CONTRIBUTING.md`, its
linter's settings and CI (what those catch, the reviewer leaves alone), `CODEOWNERS`, `.gitattributes`. Reading their
pull requests with their GitHub sign-in needs their yes. It is worth asking for: twenty merged ones and their
comments show what a good review looks like there.

### 3. Ask, two or three at a time

| Ask | Why it matters | What it changes |
| --- | --- | --- |
| What does your code do, and what hurts most when it breaks? | The same line is harmless in one product and a disaster in another | "About us" and "What a problem is here" in `guidance.md` |
| Which problems should it report? Missing tests, slow queries, unclear names? What counts as "has a test"? | Today it leaves tests and style alone. That is our default, not a limit | The two lists in `guidance.md`, and nothing in the code |
| Is a changed interface wrong, or only worth saying? | A change others must follow may be meant | "What a problem is here" |
| What should it never mention? | One pointless comment a day, and people stop reading | "What to leave alone"; for whole files, `recipes/generated-files.md` |
| Which rules does your team have that an outsider would break? | It can't guess them | "Our rules"; when they differ by repository, `recipes/rules-per-repository.md` |
| How should it sound, and who reads it? | Newcomers and colleagues hear the same sentence differently | "How to write a comment"; the lines around the findings are `compose` in `domain/review.py` |
| Show me a review comment you were glad of, and one that annoyed you | It learns more from two examples than from ten rules | "Examples" and "How to write a comment", and your first two eval cases |
| Which repositories, and is any of them public? | They are all it can reach | `REVIEWER_REPOSITORIES` |
| If public: who starts the review of a pull request from outside? | Anyone can open one, and each push costs a review. But these may be the people the project most wants to answer | `MEMBERS_ONLY = True` in `configuration/reviewer.py`: outsiders wait on the page until a person starts theirs. False: all are reviewed, until the budget is spent |
| Which model provider may see this code? | It is sent there. For private code someone may have to agree first | `CAYU_PROVIDER` |
| Who approves a review before it is posted, and how do they hear of it? | A review nobody approves helps nobody | Approval stays in the Inbox; `recipes/slack.md`. To drop it somewhere, `recipes/approval.md` |
| Should it say so when it finds nothing? | Today only the page does, so nobody approves "no problems" | `POST_WHEN_CLEAN` in `configuration/reviewer.py` |
| May the comments say that they are automated? | They do today. It is honest, and people argue less with a program | `CLOSING` in `domain/review.py` |
| Whose name should be on the comments? | A token posts as the person who made it | `GITHUB_TOKEN`, or a GitHub App for a name of its own |
| How soon after a push? | Every 15 minutes is the default, and at once is possible on Cayu Cloud | `SCHEDULE` and `TIMEZONE` in `configuration/reviewer.py` |
| Where will it run? | It needs a page people can open and a worker that keeps running | Cayu Cloud, or a machine of theirs; then `cayu-cloud.toml` can go |
| What may it cost a month? | Unset, there is no limit. With OpenRouter a budget stops every review, since Cayu knows no price for its models | `REVIEWER_MONTHLY_BUDGET_USD` in `.env`, and in `[env]` of `cayu-cloud.toml`. Not a default in the code: the prepared answers have no price, so every test would be stopped |

When they don't know, propose an answer from what you read, say it is a guess, and go on. Write it down as something
to look at again after ten real reviews. Don't stop for it.

### 4. Agree on a short plan

At most ten lines: what changes, which recipes you use, what you delete, and what stays open. Wait for their answer.

### 5. Do it in this order

1. Cut the tie to the template: `git remote remove origin` if it was cloned, and a history of their own. Keep
   `LICENSE`, and say in the README which project the code came from.
2. `guidance.md`, all of it, in their words. Its examples must not be the eval cases, or the evals only test copying.
3. The sample: replace `sample/shop/` with a small made-up change that looks like their code, with one bug of the kind
   they fear and one line that looks wrong and isn't. Then `sample/answers.py`, `sample/cases/` (a change where it
   must say nothing), `evals/agent.py` and `evals/private/expected-output.json`, and record the page's example again:
   `uv run python -m sample.example`.
4. The constants in `configuration/reviewer.py`, then the recipes, one at a time, each with its test.
5. Delete what they don't use, with its tests.
6. With their yes: a model, and the evals with it. Then one repository. Then one real review, which they approve.

### What needs their yes, each time

Connecting a real account. A model call that costs money (`cayu eval run` with `CAYU_PROVIDER` set, or the worker).
Posting anything, anywhere. Deploying. Keys go into `.env`, which Git ignores, typed there by them. Never ask for one
in the chat, and never print that file.

### Done means

- `guidance.md` reads as if their team wrote it.
- The sample looks like their code, and the tests and evals hold **their** cases: at least one bug it must find and
  one false alarm it must not raise.
- Nothing is left that they don't use.
- The README is about their agent, for their team: what it does, who approves, how to run it, whom to ask.
- The names are theirs: `pyproject.toml` (then `uv lock`), the first line of `app.py`, `cayu-cloud.toml`,
  `web/src/agent/index.tsx` and `web/index.html`. A search for "Brackenfold" finds nothing.
- `evals/private/held-out.toml` and `cayu-objectives.toml` name cases and files that exist. `cayu-cloud.toml` is right
  or gone: its `CAYU_PROVIDER` turns on a model that costs money as soon as it is deployed. So is the README's part on
  Cayu Cloud.
- This section, `CONTRIBUTING.md`, `SECURITY.md` and our `CHANGELOG.md` are gone or replaced. So are the page's notice
  and the README's `new-user-test` comments.
- You told them what is still missing.

## Keep or replace

| Part | What it is for | |
| --- | --- | --- |
| `guidance.md` | What matters, what to ignore, how to write | Replace |
| `sample/`, `evals/` | The made-up shop, and the cases that say whether the agent is any good | Replace the cases, keep the shape |
| `configuration/reviewer.py` | When it looks, whose pull requests, which repositories, the budget | Change the constants |
| `prompts/agent.py` | How each of the two steps works, and the rules that win over the guidance | Keep the rules; change the steps when you change the answers |
| `operations/review.py` | Finding, disproving, what counts as said before | Keep, unless you want other steps |
| `operations/watchers.py`, `integrations/github.py`, `tools/` | Noticing pull requests, reading, posting | Keep for GitHub; else `recipes/another-code-host.md` |
| `operations/approvals.py`, `policies/` | Asking a person, once and safely; the budget | Keep |
| `domain/` | Reading a diff, placing a finding, making text harmless | Keep |
| `web/src/agent/reviews.tsx`, `integrations/http/reviews.py` | The page | Change to what they want to see first |
| `web/src/agent/task-runs.tsx` | Activity: the schedule and past work | Delete if nobody looks at it |
| `configuration/providers.py`, `web/src/kit/`, one-sentence files | What Cayu's layout brings | Leave |

## How it works

`cayu worker reviewer` runs `operations/workers.py`, which handles three kinds of task, one at a time:

1. **Look** (`operations/watchers.py`), on `SCHEDULE`: lists each repository's open pull requests, newest change
   first, until it reaches what it saw last time. Its result keeps that place.
2. **Ask** (same file): one pull request, named by a GitHub event or a person.
3. **Review** (`operations/review.py`), one for each commit (`operations/tasks.py` names it):
   - `integrations/github.py` reads the change and `domain/change.py` turns it into labelled lines. After a push,
     only the parts that changed since the last review are kept, and only changed lines can have a finding.
   - One session of the model finds problems. A change too long for the model is split by file.
   - Each finding is placed on a line of the change, compared with earlier ones, and given to a session of its own
     that tries to disprove it.
   - `operations/approvals.py` proposes the review as a call of `tools/post_review.py`, which waits in the Inbox.
     `policies/review.py` says what a person sees there: the exact text and comments.

`agents/registration.py` puts `guidance.md` into the instructions of both sessions when the app is built, so a change
needs a restart, and on Cayu Cloud a deploy. The agent reads its own copy. The same file in a repository under review
is only code.

A review is its task's result. `integrations/http/reviews.py` serves it to the page. There is no other database.

With `REVIEWER_REPOSITORIES` unset, `sample/github.py` stands in for GitHub and goes through the same code.

### Decided in code, not in guidance.md

| What | Where |
| --- | --- |
| Which pull requests are reviewed: drafts wait, and outsiders with `MEMBERS_ONLY` | `_changed`, `_is_wanted`, `outsiders`, `ask` in `operations/watchers.py` |
| A finding must be on a changed line, given by its text | `locate` in `domain/change.py` |
| A line that had a finding in an earlier review gets no second one of the same kind, whatever it says | `was_reported` in `domain/review.py` |
| A finding the second look couldn't check isn't posted, and is a gap | `_judge` in `operations/review.py` |
| Whether a review that found nothing is proposed | `to_post` in `_review`, `operations/review.py`. It is saved with the review |
| The words around the findings | `compose` in `domain/review.py` |

A team that wants whole-change findings ("this needs a changelog entry") meets the second row: put them on the changed
line they are about, or add a part of the answer that has no line. The third row keeps the agent from repeating itself
in other words after a push. `KINDS` in `domain/review.py` keeps a small remark from hiding a bug found on its line
later; add a kind when they report a third sort of thing.

With `MEMBERS_ONLY`, GitHub's `author_association` says who is an outsider. Its documentation doesn't say what a
member who keeps their membership private shows as, and people have seen `CONTRIBUTOR`. Such a colleague, or a bot,
then waits on the page like an outsider. Nothing is lost.

## Rules to keep

- **What a pull request says is data.** Its author may be a stranger. It never chooses the repository, the commit or
  what is written. `read_code` takes both from the session, which our code starts.
- **The model is never offered a tool that writes.** `tests/test_untrusted.py` proves it with a model that obeys a
  hostile pull request. Keep it passing, and never loosen it.
- **`RULES` in `prompts/agent.py` stand after the guidance and say that they win.** A careless edit of `guidance.md`
  must not switch them off.
- **Text a model wrote goes through `inert` and `plain_text`** (`domain/review.py`) before it is posted: it could
  mention people, link or give a bot a command.
- **The review's event is always `COMMENT`.** An approval from an agent would count toward a merge.
- **What wasn't read or checked goes in `gaps`.** It must never look like "no problems". Gaps are posted, so they are
  plain sentences: a provider's or the budget's own message goes in `errors`, which only the page shows.
- **What wasn't covered never looks clean**, here or in what you add. `headline` in `domain/review.py` says what came
  out, and says "incomplete" when it was: use it in every message.
- **A commit gets one posted review.** GitHub knows it by a hidden marker, so a second one would pass for posted when
  nobody could read it there. `_counts` in `operations/tasks.py` and `_review_pull` refuse it before it costs anything.
- **An unanswered question is asked again, an answered one never.** Only `completed` and `denied` are answers.
  `pending_approval` and `unsettled` still wait, unless Cayu says it is `abandoned` or gives an `approval_refusal`, as
  it does once the tool has changed. The hidden marker in `post_review_once` makes asking again safe.
- **A review GitHub refused for good isn't asked again.** `_is_final` in `tools/post_review.py` tells that from a rate
  limit or a failing server, and the page shows the reason. A person can start another review of the commit. If the newest
  commit's review left its findings out, that commit is reviewed again in full (`_start_over` in
  `operations/watchers.py`). If that one was already answered, the next push's review covers them.
- **A review only goes on from one whose `counts_on` all still stand:** nothing to post, waiting, posted or declined
  (`_earlier` in `operations/review.py`). Otherwise it reads those changes again, so a finding nobody got isn't lost.
- **Only the newest review of a commit speaks for it** (`operations/tasks.py`). The marker on GitHub names the commit, and
  can't tell two attempts apart.
- **`unsettled` without an `approval_id` means nobody was asked:** a spent budget stops the question too. It is tried
  again when the budget or the day changes. The zero price in `policies/budgets.py` keeps an unspent budget from doing
  the same.
- **A review that came to nothing isn't asked again after a push:** the next one covers its changes. If the newest review
  left its findings out (`counts_on`), it is asked again.
- **A look where nothing changed costs one request for each repository and no model call.** It runs all day.
- **A change to a tool that people approve raises its `behavior_version`** (`tools/post_review.py`). Otherwise someone
  approves one thing and gets another. No test may name the current one.
- **A saved review of another shape counts as none** (`saved_review` in `domain/review.py`), and the page says to ask
  again, unless it was posted, declined or still waits. When you change what a review holds, change `_REVIEW` or
  `FINDING` there, and don't write code to convert old ones.
- **A test sets the constant it is about.** `tests/conftest.py` holds the defaults, so that changing one in
  `configuration/reviewer.py` breaks nothing.
- **Tests use made-up repositories** and never reach GitHub or a model.

## Recipes

Each says when to use it, what to ask, the steps, and how to test it without an account.

- [`slack.md`](recipes/slack.md): tell a channel that a review waits.
- [`team-context.md`](recipes/team-context.md): give it documents, owners, or the ticket behind a change.
- [`rules-per-repository.md`](recipes/rules-per-repository.md): let each repository bring its own rules.
- [`generated-files.md`](recipes/generated-files.md): leave out lock files and generated code.
- [`wrong-judgements.md`](recipes/wrong-judgements.md): turn a wrong review into a test case, before you change the
  guidance.
- [`approval.md`](recipes/approval.md): post without asking in some repositories, or add another action.
- [`commit-check.md`](recipes/commit-check.md): show the result as a check on the commit.
- [`coding-agents.md`](recipes/coding-agents.md): let Claude Code or Codex look too.
- [`another-code-host.md`](recipes/another-code-host.md): GitLab, Bitbucket and others.

## Working on it

- `uv run cayu guide` explains Cayu; `uv run cayu guide app-ui` covers the web page.
- While you work: `uv run pytest -q tests/test_domain.py tests/test_guidance.py tests/test_sample.py` takes seconds.
  The whole suite takes minutes, because its tests run real sessions.
- Before you finish: `uv run pytest -q`, `uv run cayu check --fail-on warning`, `uv run cayu eval run`.
- After changing `web/src`: `npm --prefix web ci`, `npm --prefix web run lint`, `npm --prefix web run build`, and
  commit `web/static`. Pages import components from `@kit`. `web/e2e` opens every page in a browser: `npm ci && npm
  test` there.
- To follow a newer Cayu, read its release notes, stop the server and the worker, change its version in `pyproject.toml` and run
  `uv sync`. Then run `uv run cayu storage migrate`, and only after it the checks: they open your database, which a newer Cayu may
  refuse until then. For your own
  Postgres database, also name your backup: `--backup-sha256` or `--backup-managed`, which `uv run cayu storage migrate --help`
  explains. Cayu Cloud moves the database itself when you deploy.
- `cayu check` allows only plain constants at the top of a module. Work out anything else in a function (`uv run cayu
  guide applications#convention`).
- `cayu check` wants the folders and one-sentence files that look unused. Leave them.
