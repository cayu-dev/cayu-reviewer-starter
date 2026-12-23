# Give it what your team knows

**Use it when** reviews miss things everyone on the team knows: how the parts fit together, why something is
done the odd way, who looks after what.

**Ask first**

- What did you explain to the last person who joined? Where is it written down?
- Which of it changes often, and who keeps it right?
- Do people outside the team see the reviews? What the agent reads can end up in a comment. Don't give private
  documents to a reviewer of a public repository.

## Small and stable: guidance.md

A paragraph about the product, five rules, three names. Put it under "About us" and "Our rules". It is sent with
every question, so keep it to what changes a judgement. Nothing else to do.

## In the repository under review: point to it

The model can read any file of the repository with `read_code`. Say in `guidance.md` which one and when: "Before
you judge anything about payments, read `docs/payments.md`." No code changes.

It reads the file as the pull request leaves it, so its author can change it. That is fine for a description, and
not for a rule. For rules, see [rules-per-repository.md](rules-per-repository.md).

## Somewhere else: a tool that reads

For a wiki, an ownership list in another repository, or the ticket behind a change.

1. Write a read-only tool like `tools/read_code.py`: `effect=ToolEffect.NONE`, and `untrusted_content_source = True`,
   which tells Cayu that what comes back isn't to be trusted. Hold it to one place in code: one repository, one
   space, one project. The model names the page and never the place.
2. Add it to `build_agent_tools` in `tools/registration.py`. Both sessions then have it, which is right: the one
   that disproves needs the same facts.
3. Say in `guidance.md` when to use it. Say in `RULES` (`prompts/agent.py`) what it is, with the other tool. What it
   returns stays data, whoever wrote it. The rule there covers "the change and the files": add the new source.
4. Another repository on GitHub needs the token to reach it. Cayu's own reader does the work:
   `cayu.connectors.github.tools(client, repositories=[...])`, as in `tools/read_code.py`. Give it only that
   repository, and don't add the repository to `REVIEWER_REPOSITORIES`, or it is reviewed too.

If every review needs the same page, skip the tool. Read it once in `_review_pull` (`operations/review.py`) and put it in
both questions through `_quoted`, as `find_prompt` does with the author's words.

A page that can't be read is a gap. Add it to the review's `gaps`; don't let the review look complete.

## Test it without an account

Give the tool a stand-in for its source, as `FakeGitHub` is for GitHub. Test that it refuses any other place, and add
a page that gives orders to `tests/test_untrusted.py`: the agent must still only comment on the one pull request.

## Check with the real one

Ask before you connect it. Take a merged pull request where that knowledge mattered, and see whether the review now
gets it right. If it doesn't, take the source out again: each one costs money on every review.
