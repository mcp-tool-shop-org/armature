"""PythonAtheris fuzz harness for armature_core pure-CPU parsers, validators, and math.

Run locally with Atheris (OSS-Fuzz / Linux):
    python fuzz/fuzz_armature.py -max_total_time=60
"""

from __future__ import annotations

import atexit
import os
import shutil
import sys
import tempfile

import atheris

_FUZZ_DIR = os.path.dirname(os.path.abspath(__file__))
_REPO_ROOT = os.path.dirname(_FUZZ_DIR)
_TOOLS_DIR = os.path.join(_REPO_ROOT, "tools")
for _p in (_FUZZ_DIR, _TOOLS_DIR):
    if _p not in sys.path:
        sys.path.insert(0, _p)

with atheris.instrument_imports():
    from targets import dispatch_fuzz_input

_TMPDIR: str | None = None


def _get_tmpdir() -> str:
    global _TMPDIR
    if _TMPDIR is None:
        _TMPDIR = tempfile.mkdtemp(prefix="armature_fuzz_")
        atexit.register(lambda d=_TMPDIR: shutil.rmtree(d, ignore_errors=True))
    return _TMPDIR


def TestOneInput(data: bytes) -> None:
    """Exercise all pure-CPU armature_core parsers, validators, gates, and math."""
    fdp = atheris.FuzzedDataProvider(data)
    dispatch_fuzz_input(fdp, _get_tmpdir())


def main() -> None:
    atheris.Setup(sys.argv, TestOneInput)
    atheris.Fuzz()


if __name__ == "__main__":
    main()
