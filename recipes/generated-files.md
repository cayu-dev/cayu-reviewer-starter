# Leave out generated files

**Use it when** pull requests carry lock files, generated clients or vendored code that nobody reviews. They
cost money to read and hide the change that matters.

**Ask first**

- Which paths does nobody read? Look yourself: `.gitattributes` (`linguist-generated`), build scripts, and what
  the last twenty pull requests changed.
- Is any of it worth a look all the same? A changed lock file can bring in a package nobody chose.

## Steps

1. In `domain/change.py`, import `fnmatchcase` from `fnmatch` and add this after `parse_file`:

```python
#: Files nobody reviews. A * also matches folders, and "*/generated/*" needs one before it.
GENERATED = ("*.lock", "*package-lock.json", "generated/*", "*/generated/*")


def without_generated(file: ChangedFile) -> ChangedFile:
    """`file` with no lines to review when it is generated. The review says it was left out."""

    if any(fnmatchcase(file.path, pattern) for pattern in GENERATED):
        return replace(file, hunks=(), unread="generated, so left out")
    return file
```

2. In `read_files` (`integrations/github.py`), import `without_generated` and write
   `files = [without_generated(parse_file(item)) for item in page.items]`.

That is all. A file with `unread` set goes into the review's `gaps`, on the page and in the posted comment, once
and not again after each push. The comment counts them when there are many, and the page names each. Such a review calls
itself incomplete. Keep it that way: the author of a pull request picks its file names, and could otherwise hide code
in one that looks generated.

Don't write the paths in `guidance.md` instead. The model would still be sent the lines, and paid for them.

## Test it without an account

Add to `tests/test_domain.py`, and import `without_generated` there:

```python
def test_a_generated_file_is_left_out_and_said():
    file = without_generated(replace(_file(), path="generated/client.ts"))
    assert not file.lines and "generated" in file.unread
    assert without_generated(_file()) == _file()
```

It needs `from dataclasses import replace`. Then add one to `tests/test_agent.py` that opens a pull request with
`uv.lock` and `app.py` in it, and checks that `uv.lock` is in the review's `gaps` and that a line of the lock file isn't
in the question the model got (`questions(provider)[0]`). Its name is there: the model hears which other files change.

## Check with the real one

Review a merged pull request that changed such a file, and read what the review says it didn't cover.
