"""The host scorer of evals.agent:build_eval, and the check its cases run.

`build_scorer` is named by [tool.cayu.improvement.host_scorers] in pyproject.toml.
Cayu Cloud's evaluator calls it in a process of its own and decides each case
from the answer the agent's run recorded, so a change to the agent never grades
itself. evals/agent.py runs the same `ExpectedAnswer` check, so it is defined once.

What each case's answer must be is in evals/private/expected-output.json, which
the evaluator withholds from the tree the agent runs in. Where it is withheld,
`ExpectedAnswer` reports itself unavailable and the host scorer decides the case.
Each check reads only the final answer: that is all the host scorer gets of a run.
"""

import hashlib
import json
from pathlib import Path
from typing import Any

from cayu.evals import EvalAssertion, EvalAssertionResult, EvalContext

EXPECTED = Path(__file__).resolve().parent / "private" / "expected-output.json"


def expected_answers() -> dict[str, dict[str, Any]] | None:
    """What each case expects by case id, or None where the file is withheld."""

    try:
        return json.loads(EXPECTED.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None


class ExpectedAnswer(EvalAssertion):
    """What a case expects is one of:

    {"stands": false}              the verdict
    {"nothing": true}              no finding at all
    {"finds": [["a", "b"], ["c"]]} each of these is found: one on line a or b, and one on line c
    """

    def __init__(self, case_id: str) -> None:
        self.case_id = case_id

    @property
    def reads_final_output_only(self) -> bool:
        return True

    @property
    def assertion_revision(self) -> str:
        # What the check compares with, so a changed reference changes the revision.
        expected = (expected_answers() or {}).get(self.case_id)
        held = json.dumps([self.name, self.case_id, expected])
        return "sha256:" + hashlib.sha256(held.encode("utf-8")).hexdigest()

    async def evaluate(self, context: EvalContext) -> EvalAssertionResult:
        answers = expected_answers()
        if answers is None:
            return self.unavailable(
                "The expected answer is withheld from this process; the host scorer decides."
            )
        if self.case_id not in answers:
            return self.error(f"expected-output.json has no {self.case_id!r}.")
        expected = answers[self.case_id]
        answer = context.structured_output
        if not isinstance(answer, dict):
            return self.failed("The agent gave no answer.")
        if "stands" in expected:
            passed = answer.get("stands") is expected["stands"]
            said = f"stands is {answer.get('stands')}: {answer.get('reason')}"
        else:
            lines = [finding["code"].strip() for finding in answer.get("findings", [])]
            missed = [] if expected.get("nothing") else [
                wanted for wanted in expected["finds"] if not set(wanted) & set(lines)
            ]  # fmt: skip
            passed = not missed and not (expected.get("nothing") and lines)
            said = f"It reports {len(lines)} problems, on: {lines}. Missed: {missed}"
        return self.passed(said) if passed else self.failed(said)


def build_scorer() -> dict[str, list[EvalAssertion]]:
    """Each case's checks by case id, for the evaluator's host scorer."""

    return {case_id: [ExpectedAnswer(case_id)] for case_id in expected_answers() or {}}
