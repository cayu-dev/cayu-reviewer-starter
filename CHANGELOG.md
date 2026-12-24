# Changes

Each version says what changed and how to bring it into a copy you have already made.

## 0.1.2

- The template uses Cayu 0.33.0. Its own code hasn't changed.
- When you approve something, the whole text now stands in its place. A long one was split into pieces before.

### In your copy

1. Move to Cayu 0.33.0 as `AGENTS.md` says under "To follow a newer Cayu". What waits for your approval then still waits, and can be approved as before. If you had
   an approval open meanwhile, open it again before you decide.

## 0.1.1

- A review that GitHub refused with an answer such as 422 or 403 was put to you again each time you approved it. Now it
  isn't, and the page says why. You can start another review of the commit there. A later review may have left out what the
  refused one found, because you had still to answer it. The newest commit is then reviewed again in full. After a rate
  limit or a failing server you are still asked again, and the page now gives the reason there too.
- After a push to a long file with many repeated lines, comparing it with the last review could take more than a minute, and
  the worker could do nothing else meanwhile. It takes a moment now. In such a file, more lines than those that changed may
  count as new.
- A carriage return inside a line of code reached the model as it was, and made one line look like two. In a comment, one
  before `/approve`, or an @ written as `&#64;`, was posted unchanged, though we break such things everywhere else. Both are
  broken now too.
- The answers we ask of a model name the type of every part.
- The README and `.env.example` say that a budget stops every review with OpenRouter, since Cayu knows no price for its
  models.
- `recipes/another-code-host.md` said that `domain/` fits every host as it is. GitLab needs both numbers of a line that
  didn't change, and Bitbucket may show the hidden marker. The recipe says what to do.
- `recipes/commit-check.md` said that a commit status works like a check. It has no neutral result, so the recipe has steps
  of its own for it.

### In your copy

1. Stop the worker and the server. Your data stays as it is.
2. Bring over `domain/`, `operations/`, `tools/post_review.py` and `integrations/http/reviews.py`, or only the changes to
   them if you changed them too. Bring `tests/test_agent.py`, `tests/test_domain.py` and `tests/test_reviews_page.py` the
   same way.
3. In `web/src/agent/reviews.tsx`, add the line `refused` to `postings`. Then `npm --prefix web ci`,
   `npm --prefix web run build`, and commit `web/static`.
4. If you followed `recipes/commit-check.md`, add `"type": "string"` before the `"enum"` of `conclusion` in
   `tools/post_review.py`. If you had raised the `behavior_version` in that file, raise it once more than you had.
5. Add `*.pem` to `.gitignore`. If you use a GitHub App, keep its key's file in `data/`.
6. With OpenRouter, take out `REVIEWER_MONTHLY_BUDGET_USD`, and set a limit on the key at OpenRouter.
7. Run the checks at the end of the README, and start both again.

A review that waits for you when you update can't be approved any more, because the tool that posts it changed. The next
look takes it out of the Inbox and asks again with the same text, if it is still about the newest commit. A review GitHub
refused before the update is asked for once more too, and if GitHub refuses it again, no longer.

## 0.1.0

The first version.
