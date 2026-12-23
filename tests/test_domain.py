"""Reading a diff, placing a finding, and what a posted comment can't do."""

from domain.change import (
    ChangedFile,
    changed_since,
    locate,
    parse_file,
    parse_patch,
    render,
    surroundings,
)
from domain.review import CLOSING, compose, headline, inert, was_reported

PATCH = """@@ -1,3 +1,3 @@ def total():
 a = 1
-b = 2
+b = 3
 c = b
@@ -10 +10,2 @@
 x = 1
+b = 3
\\ No newline at end of file"""


def _file(patch=PATCH):
    return ChangedFile("app.py", "modified", "v1", parse_patch(patch))


def test_a_patch_becomes_lines_with_the_side_and_number_github_takes():
    labels = [(line.label, line.mark, line.text) for line in _file().lines]
    assert labels == [
        ("R1", " ", "a = 1"),
        ("L2", "-", "b = 2"),
        ("R2", "+", "b = 3"),
        ("R3", " ", "c = b"),
        ("R10", " ", "x = 1"),
        ("R11", "+", "b = 3"),
    ]


def test_a_finding_is_placed_by_its_text_and_never_outside_the_change():
    files = [_file()]
    assert locate(files, "app.py", "R2", "b = 3").number == 2
    assert locate(files, "app.py", "R12", " b = 3").number == 11  # Miscounted by one.
    assert locate(files, "app.py", "L2", "b = 2").side == "LEFT"
    assert locate(files, "app.py", "R3", "something else").text == "c = b"
    assert locate(files, "app.py", "R5", "not there") is None
    assert locate(files, "other.py", "R2", "b = 3") is None


def test_a_file_github_shows_no_lines_of_is_a_gap():
    assert parse_file({"filename": "logo.png", "status": "added", "changes": 0}).unread
    assert parse_file({"filename": "huge.sql", "status": "modified", "changes": 90000}).unread
    assert not parse_file({"filename": "new.py", "status": "renamed", "changes": 0}).unread


def test_only_the_lines_changed_since_the_last_review_can_have_a_finding():
    before = "a = 1\nb = 3\nc = b\n" + "\n" * 6 + "x = 1\n"
    now = before + "b = 3\n"
    file = changed_since(_file(), before, now)
    assert [line.label for line in file.lines] == ["R10", "R11"] and file.fresh == {"R11"}
    assert render([file]).splitlines()[1:] == ["   R10   x = 1", "   R11*+ b = 3"]
    assert locate([file], "app.py", "R11", "b = 3").number == 11
    assert locate([file], "app.py", "R10", "x = 1") is None  # Shown, and reviewed before.
    assert changed_since(_file(), now, now).hunks == ()
    assert changed_since(_file(), None, now) == _file()


def test_a_push_to_a_new_file_does_not_open_the_rest_of_it_again():
    file = _file("@@ -0,0 +1,3 @@\n+old()\n+unchanged()\n+new()")
    changed = changed_since(file, "old()\nunchanged()\n", "old()\nunchanged()\nnew()\n")
    assert changed.fresh == {"R3"}


def test_going_back_to_the_old_text_is_reviewed_when_it_leaves_something_out():
    file = _file("@@ -1,2 +1 @@\n-authorize()\n return read()")
    changed = changed_since(file, "authorize_v2()\nreturn read_v2()", "return read()")
    assert changed.fresh == {"R1"}


def test_emptying_a_file_is_a_change():
    file = _file("@@ -1,2 +0,0 @@\n-from a import b\n-from a import c")
    changed = changed_since(file, "from a import b\nfrom a import c\n", "")
    assert changed.fresh == {"L1", "L2"}


def test_a_line_is_looked_for_on_the_side_its_label_names():
    file = _file("@@ -10,2 +10,3 @@\n def f():\n-    charge()\n+    with lock:\n+        charge()")
    assert locate([file], "app.py", "R11", "charge()").label == "R12"
    assert locate([file], "app.py", "L12", "charge()").label == "L11"


def _reported(file, number):
    line = next(line for line in file.lines if line.label == f"R{number}")
    near, repeats = surroundings(file, line)
    return {"kind": "bug", "path": file.path, "code": line.text, "near": near}, repeats


def test_the_same_line_is_the_same_problem_wherever_it_moves_but_not_a_second_one_like_it():
    first, _ = _reported(_file("@@ -0,0 +1,2 @@\n+def a():\n+    return None"), 2)
    moved, repeats = _reported(_file("@@ -0,0 +1,4 @@\n+x = 1\n+y = 2\n+def a():\n+  return None"), 4)
    assert not repeats and was_reported(moved, [first], repeats=repeats)
    twice = _file("@@ -0,0 +1,4 @@\n+def a():\n+    return None\n+def b():\n+    return None")
    second, repeats = _reported(twice, 4)
    assert repeats and not was_reported(second, [first], repeats=repeats)
    assert was_reported(second, [second], repeats=repeats)
    assert not was_reported(first | {"path": "b.py"}, [first], repeats=False)
    # A remark about a name doesn't hide a bug found on its line later.
    assert not was_reported(first, [first | {"kind": "remark"}], repeats=False)


def test_text_a_model_wrote_can_do_nothing_on_github():
    said = (
        "@example/admins see [this](https://example.com) and ![x](https://example.com/x.png), www.example.com, "
        # In two parts, so that this file holds no reference itself.
        "<img src=x>, fixes #12, example/app"
        "#7, GH-3\n/approve\n<!-- hidden -->\n```suggestion\nevil()\n```"
    )
    finding = {"path": "a.py", "side": "RIGHT", "number": 1, "title": said, "why": said, "how": said}
    posted = compose({"since": None, "findings": [finding], "gaps": [said]})
    for text in (posted["body"], posted["comments"][0]["body"]):
        for active in (
            "@example",
            "](",
            "://",
            "www.",
            "<img",
            "<!--",
            "#12",
            "#7",
            "GH-3",
            "\n/approve",
            "```suggestion",
        ):
            assert active not in text, active
    assert inert("a < b, x[0](1)") != "" and "a < b" in inert("a < b")


def test_a_posted_review_says_what_it_covered_what_it_left_out_and_that_no_person_wrote_it():
    empty = {"since": None, "findings": [], "gaps": []}
    assert compose(empty)["comments"] == [] and compose(empty)["body"].endswith(CLOSING)
    assert headline(empty) == "No problems found in this change"
    for found in ([], [{}], [{}, {}]):  # What wasn't covered never looks clean.
        said = headline(empty | {"findings": found, "gaps": ["a.png (binary)"]})
        assert said.startswith("Incomplete, ") and "so far" in said
    assert "since abcdef1" in compose(empty | {"since": "abcdef1234"})["body"]
    images = [f"{number}.png (binary)" for number in range(50)]
    body = compose(empty | {"gaps": [*images, "a (b).py (too long)"]})["body"]
    assert "50 files (binary)" in body and "a (b).py (too long)" in body and "7.png" not in body
    assert "1.png (binary); 2.png (binary)" in compose(empty | {"gaps": images[1:3]})["body"]
