"""Starts the verifier with nothing in reach but the standard library and the verifier itself.

    .venv/bin/python conformance/verify.py run CAPABILITY IMPLEMENTATION [options]

A verdict could otherwise depend on code that the receipt does not name: a file that is
called like a standard module, something that installed packages run at every start, a folder
or compiled file that Python would load in place of a source file, or an old compiled copy of
the verifier. No folder of this project is searched for modules: the package of the verifier is
loaded by its path. It also starts without the environment variables of whoever calls it,
because a program under test on the same account could look them up.
"""

import os  # loaded by Python before any file here could take its place
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
NOWHERE = "/nonexistent"  # where compiled copies are looked for, so that only source is run


# What the verifier needs to find programs, a place for temporary files, and the container program.
KEPT = ("PATH", "HOME", "TMPDIR", "DOCKER_HOST", "DOCKER_CONTEXT", "DOCKER_CONFIG")
MARK = "protabyte_clean_start"


def is_clean():
    return bool(sys.flags.isolated and sys.flags.no_site and sys.pycache_prefix == NOWHERE and MARK in sys._xoptions)


def restart():
    """Does not return. The same Python, without the environment, start-up hooks and compiled copies."""
    environment = {name: os.environ[name] for name in KEPT if name in os.environ}
    os.execve(sys.executable, [sys.executable, "-I", "-S", "-B", "-X", f"pycache_prefix={NOWHERE}", "-X", MARK, os.path.join(HERE, "verify.py"), *sys.argv[1:]], environment)


def load():
    """The package from its own folder. It refuses to load if anything but source files is there."""
    import importlib.util  # only now, because this start searches no folder but the library of Python

    place = os.path.join(HERE, "protabyte_conformance")
    about = importlib.util.spec_from_file_location("protabyte_conformance", os.path.join(place, "__init__.py"), submodule_search_locations=[place])
    sys.modules[about.name] = package = importlib.util.module_from_spec(about)
    about.loader.exec_module(package)


if __name__ == "__main__":
    if not is_clean():
        restart()
    try:
        load()
    except ImportError as error:
        print(f"cannot verify, no verdict: {error}", file=sys.stderr)
        sys.exit(65)
    from protabyte_conformance.__main__ import start

    sys.exit(start())
