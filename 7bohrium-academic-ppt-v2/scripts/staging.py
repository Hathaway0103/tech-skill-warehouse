"""Stage a version next to its destination using the parent's permissions.

A stage is removed on the way out unless the caller asked to keep it.  Builds keep
their stage when anything failed so that partial deliverables survive; see
``deck.build``.
"""
from contextlib import contextmanager
from shutil import rmtree
from uuid import uuid4


@contextmanager
def staging_directory(parent, keep=None):
    parent = parent.resolve()
    stage = parent / f".talk-{uuid4().hex}"
    stage.mkdir(parents=True)
    flag = keep if keep is not None else {"keep": False}
    try:
        yield stage
    finally:
        if stage.is_dir() and not flag.get("keep"):
            rmtree(stage)
