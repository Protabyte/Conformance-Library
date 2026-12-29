"""Describes an implementation, runs it as a separate process and records what it did, without judging it.

The implementation receives the input and never the case ID or the expected result.
"""

import functools
import hashlib
import importlib.metadata
import json
import marshal
import os
import re
import sys
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from . import documents
from .isolation import TIMEOUT_SECONDS, environment, packages_folder


class Implementation:
    def __init__(self, manifest_path):
        self.manifest_path = Path(manifest_path).resolve()
        self.directory = self.manifest_path.parent
        self.manifest = documents.members(documents.load(self.manifest_path), self.manifest_path.name, ("format", "id", "version", "command", "artifacts", "dependencyLocks"), ("identify", "dependencyFiles", "implementer"))
        if self.manifest["format"] != "protabyte.implementation/v0.1":
            raise documents.DocumentError(f"{self.manifest_path.name} has another format: {self.manifest['format']}")
        if not all(isinstance(self.manifest[name], list) and all(isinstance(part, str) for part in self.manifest[name]) for name in ("command", "artifacts", "dependencyLocks")) or not self.manifest["command"]:
            raise documents.DocumentError(f"command, artifacts and dependencyLocks in {self.manifest_path.name} are lists of texts, and command is not empty")

    def artifacts(self):
        """Digest of every file that defines the implementation's behavior."""
        files = {}
        for pattern in self.manifest["artifacts"]:
            matches = sorted(self.directory.glob(pattern))
            if not matches:
                raise FileNotFoundError(f"no file matches {pattern}: build the implementation first")
            for path in matches:
                files[os.path.relpath(path, self.directory).replace(os.sep, "/")] = documents.file_digest(path)
        files["implementation.json"] = documents.file_digest(self.manifest_path)
        return files

    def locks(self):
        return {path: documents.file_digest(self.directory / path) for path in self.manifest["dependencyLocks"]}

    def identify(self, stage):
        """What the implementation says it is running on. This is its own claim. None if it says nothing usable."""
        if "identify" not in self.manifest:
            return None
        ended, output = stage.run(self.manifest["identify"])
        try:
            reported = documents.parse(output.decode("utf-8"))
        except (documents.DocumentError, UnicodeDecodeError):
            return None
        return reported if ended == "exit 0" and isinstance(reported, dict) else None

    def uses_python_here(self):
        return "{python}" in self.manifest["command"][0]

    def measured(self, mechanism):
        """Python packages the subject can use, read from the environment itself. None for other languages, for a container,
        which has its own, and for a manifest without lock files, because then there are none when it runs."""
        return python_packages() if self.uses_python_here() and self.manifest["dependencyLocks"] and mechanism != "container" else None

    def problems(self, reported, mechanism):
        """Reasons not to trust what this implementation is made of. Empty when its dependencies are the pinned ones."""
        found = []
        listed = self.artifacts().keys() - {"implementation.json"}
        if not listed:
            found.append("the manifest lists no artifacts, so a change to the implementation would go unnoticed")
        for part in self.manifest["command"]:
            if "{" not in part and (self.directory / part).is_file() and os.path.normpath(part).replace(os.sep, "/") not in listed:
                found.append(f"the command uses {part}, but the manifest does not list it as an artifact")
        # Hashed here, so this does not rely on what the implementation says about itself.
        for name, expected in self.manifest.get("dependencyFiles", {}).items():
            path = self.directory / name
            if not path.is_file():
                found.append(f"dependency file {name} is missing")
            elif documents.file_digest(path) != expected:
                found.append(f"dependency file {name} is not the pinned one")
        locks, pinned = self.manifest["dependencyLocks"], {}
        for lock in locks:
            pinned.update(_pinned_versions(self.directory / lock))
        found += self._not_described(locks)
        libraries = self._libraries()
        found += self._unpinned(libraries, pinned)
        if not locks:
            return found
        if not self.uses_python_here() and not libraries and not self.manifest.get("dependencyFiles"):
            found.append("dependencies are locked, but dependencyFiles does not name their files, so a changed library would go unnoticed")
        if self.uses_python_here() and mechanism == "container":
            return [*found, "the Python packages inside the image cannot be compared with the lock file"]
        if self.measured(mechanism):
            installed = self.measured(mechanism)["versions"]
            wrong = [f"dependency {name} is {installed.get(name, 'not installed')}, but the lock file pins {version}" for name, version in pinned.items() if installed.get(name) != version]
            unlocked = [f"dependency {name} is installed, but is not in any lock file" for name in installed if name not in pinned]
            return [*found, *wrong, *unlocked] or not_from_locked_wheels(tuple(str(self.directory / lock) for lock in locks if not lock.endswith(".json")))
        reported = (reported or {}).get("dependencies")
        if not isinstance(reported, list) or not reported or not all(isinstance(d, dict) and {"name", "version"} <= d.keys() for d in reported):
            return [*found, "dependencies are locked, but the implementation does not report which ones it uses"]
        for dependency in reported:
            name, version = str(dependency["name"]), dependency["version"]
            expected = pinned.get(_plain(name))
            if expected is None:
                found.append(f"dependency {name} is not in any lock file")
            elif expected != version:
                found.append(f"dependency {name} is {version}, but the lock file pins {expected}")
        return found

    def _not_described(self, locks):
        """A .NET build says in a .deps.json file which libraries it uses. Without that file in the list, nobody would know."""
        listed = [name for name in self.artifacts() if name.endswith(".deps.json")]
        beside = {os.path.relpath(path, self.directory).replace(os.sep, "/") for name in self.artifacts() if name.endswith(".dll") for path in [(self.directory / name).with_suffix(".deps.json")] if path.is_file()}
        found = [f"{name} says which libraries the build uses, but the manifest does not list it as an artifact" for name in sorted(beside - set(listed))]
        if not listed and not beside and (Path(self.manifest["command"][0]).name == "dotnet" or any(lock.endswith(".json") for lock in locks)):
            found.append("this is a .NET build, but no .deps.json file says which libraries it uses")
        return found

    def _libraries(self):
        """{(package, version): [file names]} from the .deps.json files that a .NET build writes beside its output."""
        found = {}
        for name in self.artifacts():
            if name.endswith(".deps.json"):
                document = documents.load(self.directory / name)
                packages = {library for library, about in document.get("libraries", {}).items() if about.get("type") != "project"}
                for target in document.get("targets", {}).values():
                    for library, about in target.items():
                        if library in packages:
                            found.setdefault(tuple(library.rsplit("/", 1)), []).extend(Path(file).name for part in ("runtime", "native", "runtimeTargets") for file in about.get(part, {}))
        return found

    def _unpinned(self, libraries, pinned):
        """The build itself says which libraries it uses. Each has to be locked, and each of its files pinned."""
        files = {Path(name).name for name in self.manifest.get("dependencyFiles", {})}
        found = [f"the build uses {name} {version}, but the lock file pins {pinned.get(_plain(name), 'nothing for it')}" for name, version in libraries if pinned.get(_plain(name)) != version]
        return found + [f"the build uses {file} from {name} {version}, but dependencyFiles does not pin it" for (name, version), each in libraries.items() for file in each if file not in files]


# pip writes these itself. Some hold the path of the environment, or the digest of a file that does.
WRITTEN_BY_PIP = r"pip-[^/]+\.dist-info/|[^/]+\.dist-info/(RECORD|INSTALLER|REQUESTED|direct_url\.json)$"


@functools.lru_cache(maxsize=1)
def _installed_files():
    folder = packages_folder()
    return {p.relative_to(folder).as_posix(): documents.file_digest(p) for p in folder.rglob("*") if p.is_file() and "__pycache__" not in p.parts and p.parts[len(folder.parts)] != "pip"}


@functools.lru_cache(maxsize=1)
def python_packages():
    """Versions, and one digest over every file of a package. {python} is the verifier's own Python, so both can be read here.

    What pip notes about the installation is left out, because it is different in every folder. No program gets behavior from it.
    """
    versions = {_plain(d.metadata["Name"]): d.version for d in importlib.metadata.distributions(path=[str(packages_folder())])}
    versions.pop("pip", None)
    text = "\n".join(f"{digest}  {name}" for name, digest in sorted(_installed_files().items()) if not re.match(WRITTEN_BY_PIP, name))
    return {"versions": dict(sorted(versions.items())), "sha256": hashlib.sha256(text.encode("utf-8")).hexdigest()}


@functools.lru_cache(maxsize=None)
def not_from_locked_wheels(locks):
    """How the installed packages differ from the archives that the lock files name by hash. Empty if they do not.

    pip compares an archive with the lock when it installs it, and never looks again. So the archives are kept in
    .wheels beside the lock file, and every installed file is compared with them here.
    """
    settings = environment() / "pyvenv.cfg"
    if settings.is_file() and re.search(r"^\s*include-system-site-packages\s*=\s*true\s*$", settings.read_text(encoding="utf-8"), re.IGNORECASE | re.MULTILINE):
        return ["the environment also uses packages from outside it, and no lock file covers those"]
    allowed, wheels = {}, []
    for lock in map(Path, locks):
        for name, hashes in re.findall(r"^([A-Za-z0-9._-]+)==[^\n]*((?:\n[ \t]+--hash=sha256:[0-9a-f]{64}[^\n]*)*)", lock.read_text(encoding="utf-8"), re.MULTILINE):
            allowed.setdefault(_plain(name), set()).update(re.findall(r"sha256:([0-9a-f]{64})", hashes))
        wheels += sorted((lock.parent / ".wheels").glob("*.whl"))
    expected, seen = {}, set()
    for wheel in wheels:
        name = _plain(wheel.name.split("-")[0])
        if documents.file_digest(wheel) not in allowed.get(name, ()):
            return [f"the archive {wheel.name} is not the one that the lock file names"]
        seen.add(name)
        with zipfile.ZipFile(wheel) as archive:
            for item in archive.namelist():
                path = re.sub(r"^[^/]+\.data/(purelib|platlib)/", "", item)
                if not item.endswith("/") and not re.match(r"[^/]+\.data/", path) and not path.endswith(".dist-info/RECORD"):
                    expected[path] = hashlib.sha256(archive.read(item)).hexdigest()
    absent = sorted(allowed.keys() - seen)
    if absent:
        return [f"there is no archive of {absent[0]} in .wheels, so the installed packages cannot be compared with the lock file"]
    installed = {name: digest for name, digest in _installed_files().items() if not re.match(WRITTEN_BY_PIP, name)}
    wrong = [f"the installed file {name} is in no package that the lock file names" for name in installed if name not in expected]
    wrong += [f"the installed file {name} is not the one in its package" for name, digest in installed.items() if expected.get(name, digest) != digest]
    wrong += [f"the file {name} is missing from the installed packages" for name in expected if name not in installed]
    return sorted(wrong)[:5] or _compiled_from_something_else()


def _compiled_from_something_else():
    """Python runs a compiled copy in place of the source if its time and size fit, whatever is in it."""
    folder, found = packages_folder(), []
    for name in _installed_files():
        source = folder / name
        # The place where the subject looks. The verifier itself was told to look elsewhere.
        compiled = source.parent / "__pycache__" / f"{source.stem}.{sys.implementation.cache_tag}.pyc"
        if name.endswith(".py") and compiled.is_file():
            try:
                same = marshal.loads(compiled.read_bytes()[16:]) == compile(source.read_bytes(), str(source), "exec", dont_inherit=True)
            except (ValueError, EOFError, TypeError, SyntaxError):
                same = False
            if not same:
                found.append(f"the compiled copy of the installed file {name} was not made from it")
    return sorted(found)[:5]


def _plain(name):
    return name.lower().replace("_", "-")


def _pinned_versions(path):
    """NuGet packages.lock.json, or a pip requirements file with exact versions."""
    if path.suffix == ".json":
        frameworks = documents.load(path)["dependencies"].values()
        return {_plain(name): entry["resolved"] for packages in frameworks for name, entry in packages.items() if "resolved" in entry}
    pins = re.findall(r"^([A-Za-z0-9._-]+)==([^\s\\;]+)", path.read_text(encoding="utf-8"), re.MULTILINE)
    return {_plain(name): version for name, version in pins}


def observe(stage, capability, case_ids, timeout=TIMEOUT_SECONDS):
    """Return {case ID: observation}. An observation says how the process ended, and what it answered if it did."""
    return dict(zip(case_ids, ask_all(stage, [request(capability, capability.cases[case_id]["input"]) for case_id in case_ids], timeout)))


def request(capability, data):
    whole = {"protocol": "protabyte.invoke/v0.1", "capability": capability.specification["id"], "version": capability.specification["version"], "input": data}
    return json.dumps(whole).encode("utf-8")


def ask_all(stage, requests, timeout=TIMEOUT_SECONDS):
    """Each request goes to a new process, a few at a time. The answers are in the order of the requests."""
    with ThreadPoolExecutor(max_workers=max(2, min(12, (os.cpu_count() or 1) - 2))) as pool:
        return list(pool.map(lambda data: ask(stage, data, timeout), requests))


def ask(stage, request, timeout=TIMEOUT_SECONDS):
    """Send exact bytes and record what happened. Nothing is judged here."""
    return observation(*stage.run(stage.implementation.manifest["command"], request, timeout))


def observation(ended, output):
    if ended != "exit 0":
        return {"ended": ended}
    try:
        return {"ended": ended, "outcome": documents.parse(output.decode("utf-8"))}
    except (documents.DocumentError, UnicodeDecodeError) as error:
        return {"ended": ended, "unreadable": str(error)[:200]}
