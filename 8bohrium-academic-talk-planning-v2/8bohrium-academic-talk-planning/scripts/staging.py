"""Stage a version next to its destination using the parent's permissions."""
from contextlib import contextmanager
from shutil import rmtree
from uuid import uuid4


@contextmanager
def staging_directory(parent):
    parent = parent.resolve()
    stage = parent / f".talk-{uuid4().hex}"
    stage.mkdir()
    try:
        yield stage
    finally:
        if stage.is_dir():
            rmtree(stage)
