"""What decides a verdict besides the material: the files of the verifier, the Python that runs them, and what else is in that process.

An approval covers all of it, so it holds for one build of Python. That a runtime is identified by hashing its files is a
choice of this prototype and no rule for others. The digest of a container image, a lock file with hashes or a store path
can serve the same purpose. What matters is that the identity is complete and that a receipt states it.

The forms are those of in-toto: a ResourceDescriptor for each part, and dirHash for a folder. Anyone can work them out
without this program.
"""

import ctypes
import functools
import hashlib
import importlib.machinery
import os
import sys
import sysconfig
from pathlib import Path

from . import AT_START, documents, only_source

# Folders that take administrator rights to change. What is in them belongs to the operating system, whose version a receipt names.
SYSTEM = ("/usr/lib/", "/usr/lib64/", "/lib/", "/lib64/", "/System/", "/Library/Apple/")
LEFT_OUT = {"__pycache__", "site-packages"}  # compiled copies are not used by the verifier, and packages are not in its reach


def files(folders, single):
    """{name: digest} for every file in the folders of the verifier, and for these single files. Refuses anything there that is not plain source."""
    found = {f"{folder.name}/{name}": folder / name for folder in folders for name in only_source(folder)}
    found.update({path.name: path for path in single if path.is_file()})
    return {name: documents.file_digest(path) for name, path in found.items()}


def folder_digest(folder):
    """in-toto dirHash: the digest of what `sha256sum` prints for every file, in the order of their names. A link to a file counts as that file."""
    names = sorted(path.relative_to(folder).as_posix() for path in folder.rglob("*") if path.is_file() and not LEFT_OUT & set(path.relative_to(folder).parts))
    return hashlib.sha256("".join(f"{documents.file_digest(folder / name)}  {name}\n" for name in names).encode("utf-8")).hexdigest()


def _library():
    return Path(sysconfig.get_path("stdlib")).resolve()


def _native():
    """Every program and library file in this process, as the system lists them, or None if it does not say."""
    if sys.platform == "darwin":
        system = ctypes.CDLL(None)
        system._dyld_get_image_name.restype = ctypes.c_char_p
        return {os.fsdecode(system._dyld_get_image_name(number) or b"") for number in range(system._dyld_image_count())} - {""}
    try:
        lines = Path("/proc/self/maps").read_text(encoding="utf-8").splitlines()
    except OSError:
        return None
    return {line.split(maxsplit=5)[5] for line in lines if "x" in line.split()[1] and line.split(maxsplit=5)[5:] and line.split(maxsplit=5)[5].startswith("/")}


def _outside():
    """The native files of this process that belong neither to the system nor to the library folder of Python."""
    library = _library()
    paths = {Path(name).resolve() for name in _native() or () if not name.startswith(SYSTEM)} | {Path(sys.executable).resolve()}
    return {path for path in paths if path.is_file() and not path.is_relative_to(library) and not LEFT_OUT & set(path.parts)}


@functools.lru_cache(maxsize=1)
def _named():
    return _outside()


@functools.lru_cache(maxsize=1)
def runtime():
    """The Python that runs this, as in-toto ResourceDescriptors: its standard library as one folder, and each native file from outside the system."""
    parts = [{"name": "/".join(path.parts[-2:]), "digest": {"sha256": documents.file_digest(path)}} for path in _named()]
    return [{"name": "python standard library", "digest": {"dirHash": folder_digest(_library())}}, *sorted(parts, key=lambda part: (part["name"], part["digest"]["sha256"]))]


def strangers(own):
    """What is in this process and belongs neither to the verifier nor to Python. Nothing, if it was started with verify.py.

    own: the paths of the verifier's own files. In a test tool there is always something, and any of it could change an
    answer here. So no pass comes out of such a process, while the comparison stays useful.
    """
    library, own, found = _library(), {str(path) for path in own}, set()
    for name, module in list(sys.modules.items()):
        spec = getattr(module, "__spec__", None)
        if spec is not None and spec.origin in ("built-in", "frozen") or getattr(spec, "loader", None) is importlib.machinery.BuiltinImporter:
            continue
        if spec is None and not hasattr(module, "__file__") and getattr(sys.modules.get(name.rpartition(".")[0]), name.rpartition(".")[2], None) is module:
            continue  # a part of another module, such as pyexpat.errors, and that one is looked at by itself
        origin = getattr(spec, "origin", None) or getattr(module, "__file__", None)
        path = Path(origin).resolve() if origin else None
        if path is None or not (str(path) in own or (path.is_relative_to(library) and not LEFT_OUT & set(path.relative_to(library).parts))):
            found.add(name.partition(".")[0])
    if _native() is None:
        found.add("native libraries, which cannot be listed on this system")
    found |= {f"{path.name}, which was loaded after the runtime was identified" for path in _outside() - _named()}
    return sorted(found)


def changed_since_start(package):
    """Whether the source of the verifier was changed after it was loaded. The digests would then name what did not run."""
    return {name: documents.file_digest(package / name) for name in only_source(package)} != AT_START
