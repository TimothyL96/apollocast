"""Shared support for Apollo Cast tests."""

import os
from contextlib import contextmanager


@contextmanager
def patched_environment(updates):
    """Change only the named keys so Windows keeps unrelated native empty values."""
    previous = {key: os.environ.get(key) for key in updates}
    try:
        os.environ.update(updates)
        yield
    finally:
        for key, value in previous.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
