# Change what a person approves

Today every review waits in the Inbox until a person approves the exact text. Two changes people ask for.

## Post without asking in some repositories

**Use it when** the owner has approved many reviews in a repository and declined almost none. Look at the
Reviews page before you agree: how many of the last twenty did they decline, and why?

**Tell them the risks.** A wrong finding is posted under their name before anyone reads it. A pull request is a
stranger's text, and can mislead the model into writing something silly or rude in public. What it can't do stays
the same: only comments, only on that pull request, no links or mentions. Start with one private repository.

1. In `configuration/reviewer.py`:

```python
#: Repositories where a review is posted with no person approving it. Every other one still asks.
POST_WITHOUT_ASKING: tuple[str, ...] = ("example/app",)
```

2. In `build_tool_policy` (`policies/tools.py`), choose the rule, and import `RequiredAllowlistRule` from
   `cayu.tools` and `POST_WITHOUT_ASKING` from `configuration.reviewer`. The empty tuple has to keep `EveryCallRule`:

```python
    rule = (
        RequiredAllowlistRule("repository", values=POST_WITHOUT_ASKING)
        if POST_WITHOUT_ASKING
        else EveryCallRule()
    )
```

   and put `{"post_review": (rule,)}` in place of `{"post_review": (EveryCallRule(),)}`.

3. Names must be written as in `REVIEWER_REPOSITORIES`, capitals included. The rule compares them exactly, and a
   name that doesn't match asks, which is the safe side.
4. Say it on the page and in the README, so that nobody is surprised.

Test it as `test_nothing_is_posted_before_a_person_approves_whatever_the_repository` in `tests/test_agent.py` does,
which you change: set `policies.tools.POST_WITHOUT_ASKING` to `("example/web",)` with `monkeypatch.setattr` before
`make_app`, approve nothing, and check that `github.posted` has the review of `example/web` and no other.

**Start with asking, and stop later.** Leave the tuple empty until they have seen enough reviews. Then they add the name
and restart the page and the worker. Don't switch on a date: that would happen whatever the reviews were like. A review
that waits at that moment keeps waiting for its answer; only the next ones are posted by themselves.

Leave `tests/test_untrusted.py` as it is, asking for approval. Copy its test and let the copy post without asking:
what an obedient model can do must be the same.

## Add another action

**Use it when** the agent should do one more thing, such as set a label or open an issue.

**Ask first:** what exactly may it write, where, and can it be undone? If it can't, it always asks.

1. Write a tool like `tools/post_review.py`. Its arguments are all a person needs to see. Check the repository with
   `configured_repository` in `run`. Make a repeat harmless and say how in `effect`: `cayu guide tool-effects`.
   `ensure_label` and `file_issue_once` in `cayu.connectors.github` already are.
2. Add it to `proposal_tools` in `agents/registration.py`. Leave it out of `build_agent_tools`: the model is never
   offered something that writes.
3. Add its name to the policy in `policies/tools.py` with `EveryCallRule()`, and to `SHOWN` in `policies/review.py`
   with the arguments a person sees.
4. Ask with `app.propose_tool_call(AGENT.name, YourTool.spec.name, arguments, session_id=..., title=...)`, as
   `propose` in `operations/approvals.py` does. Name the session after the review and the action
   (`f"{review_id}-label"`), so that a review that starts over doesn't ask twice. `propose` also asks again after a
   failure. Copy that part only if the action needs it.
5. Add the permission in `connect()` (`integrations/github.py`) and the scope in `receive_events`
   (`operations/watchers.py`).

Test that nothing is written before the approval, that it is written once after two approvals of the same thing, and
that the model isn't offered it. `FakeGitHub` answers most of GitHub; `github.route(...)` adds what it doesn't, as
`PretendGitHub` in `sample/github.py` does for reviews.
