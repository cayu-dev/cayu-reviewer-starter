# Turn a wrong review into a test

**Use it when** the agent posted something wrong, missed a bug, or dropped a finding it should have kept. Do this
before you change `guidance.md`: without the case you can't tell whether the change helped, or what else it broke.

**Ask first**

- Which pull request, and what should the review have said?
- May this code be kept in the agent's repository? If not, rebuild the same mistake in a few made-up lines.

Look on the Reviews page which step went wrong. A finding under "dropped" was found, and the second look threw
it out, with its reason. A finding that isn't there at all was never made.

## Steps

The example is a false alarm: the agent says a late fee is charged twice, but the caller checks that first.

1. Keep the smallest code that shows it, before and after the change: `sample/cases/late_fee/before/fees.py` and
   `sample/cases/late_fee/after/fees.py`. Include what a reviewer has to read to get it right. Here that is the caller.
   This is `after`; in `before`, line 2 is `pass`.

```python
def add_late_fee(order):
    order.total_cents += 500
    order.late_fee = True


def nightly(orders):
    for order in orders:
        if not order.late_fee:
            add_late_fee(order)
```

2. Write down what the agent said, in `sample/answers.py`, as `ODDITY` is, and what is right, as `ODDITY_FALLS` is:

```python
LATE_FEE = {
    "kind": "bug",
    "path": "fees.py",
    "line": "R2",
    "code": "    order.total_cents += 500",
    "title": "The late fee can be charged twice",
    "why": "Nothing here checks whether the fee was charged before.",
    "how": "Call add_late_fee twice for one order.",
}
LATE_FEE_FALLS = {"stands": False, "reason": "nightly() only calls it for an order with no fee yet."}
```

   In `answer`, before the last `else`, add
   `elif LATE_FEE["title"] in question: result = LATE_FEE_FALLS`. That is only for runs without a model.
3. Add the case to `_requests` in `evals/agent.py`, and import `LATE_FEE` there. `open_case` makes a pull request of its own
   from the folder:

```python
        "leaves-the-late-fee-alone": _judges(*open_case(github, "late_fee", "Charge a late fee"), LATE_FEE),
```

   For a bug it missed, or a change where it should say nothing, use `_finds(*open_case(...))`. The prepared answers then
   need the finding too: `answer` finds nothing in a change it doesn't know.
4. Add what is right to `evals/private/expected-output.json`: `{"stands": false}`. For `_finds` it is `{"nothing": true}`,
   or `{"finds": [["one line"], ["another", "or this one"]]}`, where the agent must find something for each inner list.
   Give a line as it is in the file, without the spaces around it.
5. Run `uv run cayu eval run` with no model: the case must pass with the prepared answer.
6. Ask before this one, since it costs money: run it with their model, before you change anything. If the case passes
   already, run it a few times. A case that fails one time in five is still a problem.
7. Now change `guidance.md`. Say the general thing ("read what calls the code before you report a missing check"), not
   the answer to this case, and don't use the case as an example there. Run all the cases again.

To keep a case honest, put its id into `sealed` in `evals/private/held-out.toml`. Improvement runs on Cayu Cloud then
judge changes by it without having seen it.

When the shop itself, its answers or the shape of a review changes, record the example the page shows again:
`uv run python -m sample.example`. It uses the prepared answers and calls no model.
