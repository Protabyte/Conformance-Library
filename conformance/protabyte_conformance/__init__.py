"""Independent behavioral verification (experimental prototype).

Uses only the Python standard library and shares no code with any implementation
under test. It never evaluates CEL: it compares what an implementation did with
expected answers, with checks written from the statements, and with the profile.
"""

import hashlib
import os

VERSION = "0.5.0"


def only_source(folder):
    """The names of the files in a folder of the verifier. Everything else that Python could load in their place is refused.

    For `import evaluation` Python prefers a folder evaluation/ and a compiled evaluation.so to evaluation.py. Compiled
    copies in __pycache__ may be there: verify.py starts Python so that it never looks at them. Python never loads a text (.md).
    """
    names = []
    for entry in sorted(os.scandir(folder), key=lambda entry: entry.name) if os.path.isdir(folder) else ():
        if entry.name == "__pycache__" and entry.is_dir(follow_symlinks=False) or entry.name.endswith(".md") and entry.is_file(follow_symlinks=False):
            continue
        if entry.is_symlink() or not entry.is_file() or not entry.name.endswith(".py"):
            raise ImportError(f"{entry.name} in {os.path.basename(folder)}/ is not a source file of the verifier. Python could load it in place of one, so nothing is run. Look at it, and remove it if it does not belong there")
        names.append(entry.name)
    return names


def _digest(path):
    with open(path, "rb") as file:
        return hashlib.sha256(file.read()).hexdigest()


# Before any other file of this package is loaded.
_FOLDER = os.path.dirname(os.path.abspath(__file__))
AT_START = {name: _digest(os.path.join(_FOLDER, name)) for name in only_source(_FOLDER)}
