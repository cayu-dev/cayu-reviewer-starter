# Pull request reviewer starter

An agent that reviews pull requests for real problems, tries to prove each one wrong, and posts what is left once
you approve. This is a template: a small working example, and the guidance with which your coding agent turns it
into yours. It is built on [Cayu](https://github.com/cayu-dev/cayu).

## Make it yours

Paste this into Claude Code or Codex, in an empty folder:

```text
Help me build an agent that reviews our pull requests, starting from this template:
https://github.com/cayu-dev/cayu-reviewer-starter

1. Clone it into a new folder and read AGENTS.md.
2. Run it on its made-up data and show me what it does.
3. Ask me about us, a few questions at a time: what our code does, what a good review looks like here, which problems matter, what to leave alone, and who approves what it posts.
4. Agree a short plan with me. Then change the guidance, code, tests and evals to fit us, and take out what we don't need.
5. Show me the result, and tell me what is still missing.

Ask me before you connect a real account, spend money on a model or deploy anything. Never ask me to paste a key into this chat.
```

[`AGENTS.md`](AGENTS.md) tells it what to ask you, and [`recipes/`](recipes) has a page for each common change.

## See it work first

You need [uv](https://docs.astral.sh/uv/), and no account or model key.

<!-- new-user-test: setup -->
```bash
uv sync
```

<!-- new-user-test: serve http://127.0.0.1:8000/reviews -->
```bash
uv run cayu serve --identity-proxy --as you --role admin
```

Open <http://127.0.0.1:8000/>. You see the review of a made-up shop's pull request, with one bug and one odd-looking
line that is fine. Its answers were written by hand, since there is no model yet. The command signs you in, on this
machine only. With `--dev` nobody is signed in, and approving is refused.

## How it works, and why

1. **It looks for changed pull requests** every 15 minutes. When nothing changed, that costs no model call.
2. **It reads what is new**, once. People stop reading a reviewer that says the same thing twice.
3. **One session of the model looks for problems.** It has your `guidance.md` and one tool, which reads the code around
   the change. What counts as a problem is your judgement, so it is in a file you can edit without programming.
4. **A new session tries to disprove each problem.** It gets only the claim and the code, because a model
   that checks its own work tends to agree with itself. What falls is kept on the page with the reason.
5. **Code checks what code can.** Each problem must sit on a line that really changed. The page says what couldn't
   be read or checked, so silence never means "I didn't look".
6. **You approve.** The review waits in the Inbox with the exact text: choose *Show review*, then *Approve*. It is
   posted once, even if the program stops halfway. A review that found nothing is only shown on the page.

A pull request may try to give orders. So the model gets no tool that writes, and can't choose another repository.

## What you'll probably change, and what to keep

Change `guidance.md` first, then the sample and the evals, so that they test your cases, and how often it looks
(`configuration/reviewer.py`). Keep the second session, the approval, and the "Rules to keep" in `AGENTS.md`.

## Connect your own accounts

Copy `.env.example` to `.env` and switch on the lines you need. The page and the worker both need it: with
different settings, what the worker asks can't be approved.

1. **Repositories.** `REVIEWER_REPOSITORIES`, such as `example/app,example/api`. It reads and writes in no other.
2. **A model.** `CAYU_PROVIDER` and that provider's key.
3. **GitHub.** `GITHUB_TOKEN`, a fine-grained token for only those repositories, with *Contents: read* and *Pull
   requests: read and write*. Reviews carry its owner's name, or that of a GitHub App if you use one. Keep an App's key
   file in `data/`, which Git ignores.

<!-- new-user-test: skip runs until it is stopped, and needs accounts -->
```bash
uv run --env-file .env cayu serve --identity-proxy --as you --role admin
uv run --env-file .env cayu worker reviewer   # in a second terminal
```

With only a model set, the worker reviews the made-up shop. The first look at a real repository leaves its open pull
requests alone; for one of those, choose **Review a pull request** on the page.

## What it costs

A review is one model session for the change and one for each problem found. `REVIEWER_MONTHLY_BUDGET_USD` stops
the model calls once a month's have cost that much. Finished reviews are put to you when there is budget again. A pull
request that came up meanwhile isn't: its review failed, and you ask for it on the page. Unset, there is no limit.
In a public repository, set a budget and `MEMBERS_ONLY = True` in `configuration/reviewer.py`. What people from outside
open is then listed on the page, and costs nothing until you start its review.

A budget only works with a model whose price Cayu knows. It knows none of OpenRouter's: with a budget and
`CAYU_PROVIDER=openrouter`, nothing is reviewed, and the page says why. Leave the budget out there, and limit the key at
OpenRouter.

## What it can and can't do

- It posts comments that say they are automated, with no mentions, links or images. It never approves, requests
  changes, merges, pushes or edits, and it doesn't run the code.
- It can be wrong or misled. Read a review as you would a colleague's. Decline one and it isn't proposed again.

## Put it on Cayu Cloud

<!-- new-user-test: skip needs a Cayu Cloud account -->
```bash
uv run cayu cloud login
uv run cayu cloud deploy .
uv run cayu cloud env set REVIEWER_REPOSITORIES=example/app --application cayu-reviewer-starter
```

The model comes from Cloud, with no key. GitHub is reached through a connection to a GitHub App, in place of
`GITHUB_TOKEN`. An admin adds it (`uv run cayu cloud connections add github-app --help`), then:

<!-- new-user-test: skip needs a Cayu Cloud account -->
```bash
uv run cayu cloud connections bind github CONNECTION --application cayu-reviewer-starter --repository example/app
uv run cayu cloud connections github-events enable CONNECTION
```

The second command lets GitHub tell the agent about a pull request at once, and says what to switch on in the App. A
look each hour is then enough: `SCHEDULE = "0 * * * *"`.

## Checks

<!-- new-user-test: check -->
```bash
uv run pytest -q
uv run cayu check --fail-on warning
uv run cayu eval run
```

The last asks whether the agent finds the bug and leaves the odd line alone. With `CAYU_PROVIDER` set it costs money.
Without it, prepared answers stand in, and only the test itself is tested.

Licensed under [Apache 2.0](LICENSE).
