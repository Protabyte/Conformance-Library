"""Runs the subject where it can reach its own listed files, its runtime, and little else.

This guards against accidents: a program that needs a file nobody listed, or a test that finds the
answers by mistake. It is not a barrier against a program that wants to get out.

The mechanisms are existing ones: the macOS sandbox, or a container. If neither is
available the subject can still be run, but the result says that the answers were
within its reach, and no Pass comes out of that.
"""

import functools
import hashlib
import os
import re
import shutil
import signal
import subprocess
import sys
import sysconfig
import tempfile
import threading
import time
import uuid
from pathlib import Path

from . import documents

TIMEOUT_SECONDS = 20
# More than any outcome of these specifications. A program that writes more is stopped, so that it cannot fill the memory of the verifier.
MOST_OUTPUT = 1 << 20
# By full path, so that no other program of this name is used. macOS does not let anyone replace this file.
SANDBOX = "/usr/bin/sandbox-exec"
IMAGE_NAME = r"[A-Za-z0-9][A-Za-z0-9._/:@-]*"  # never something that the container program would read as an option
# The same small environment for every subject and every mechanism.
ENVIRONMENT = {
    "PATH": "/usr/local/bin:/usr/bin:/bin", "HOME": "/nonexistent", "LC_ALL": "C.UTF-8", "TZ": "UTC",
    "DOTNET_EnableDiagnostics": "0", "DOTNET_NOLOGO": "1", "PYTHONDONTWRITEBYTECODE": "1",
}
# Only folders that take administrator rights to change. A program could otherwise get its behavior from a file that its manifest does not list.
SYSTEM_FOLDERS = ("/usr/lib", "/usr/bin", "/usr/sbin", "/usr/libexec", "/usr/share", "/bin", "/System", "/Library/Apple", "/Library/Developer", "/Library/Java",
                  "/private/etc", "/private/var/db/dyld", "/private/var/db/timezone")
# Whatever is not allowed is denied. Of two lines that fit, the later one counts. Runtimes from a package manager load shared libraries
# of other packages, and OpenSSL its settings, so those can be read there, and nothing else. The last two lines repeat the two ways out that matter most.
MACOS_POLICY = """(version 1)
(deny default)
(allow process-exec process-fork sysctl-read file-read-metadata file-map-executable)
(allow signal (target self))
(allow file-read* (literal "/") (literal "/dev/null") (literal "/dev/random") (literal "/dev/urandom") {folders})
{writable}
(allow file-read* (regex #"^/(opt/homebrew|usr/local)/(.*[.]dylib|etc/openssl@[0-9]+/openssl[.]cnf)$"))
(deny file-read* (regex #"/site-packages(/|$)"))
{packages}
(allow file-write-data (literal "/dev/null"))
(deny mach-lookup)
(deny network*)
"""


class IsolationError(Exception):
    pass


def environment():
    return Path(sys.executable).parent.parent


def without_place(text):
    """The same text for every folder that the environment can be in, so that two machines can give the same receipt."""
    return text.replace(str(environment().resolve()), "ENVIRONMENT").replace(str(environment()), "ENVIRONMENT")


def packages_folder():
    """Where the packages of this Python are. Worked out here, because the verifier starts without them."""
    prefix = str(environment() if (environment() / "pyvenv.cfg").is_file() else Path(sys.base_prefix))
    return Path(sysconfig.get_path("purelib", vars={"base": prefix, "platbase": prefix}))


def default_mechanism():
    return "macos-sandbox" if sys.platform == "darwin" and os.path.isfile(SANDBOX) else "none"


@functools.lru_cache(maxsize=None)
def opened(folder):
    """One digest over a folder that the subject may read and that its user can change, so that the receipt names what is there."""
    return _tree([folder])


def _tree(folders):
    """One digest over every file in these folders, without packages that were added and without compiled copies."""
    lines = []
    for number, folder in enumerate(folders):
        for path in sorted(folder.rglob("*")) if folder.is_dir() else [folder]:
            if path.is_file() and not {"__pycache__", "site-packages"} & set(path.parts[len(folder.parts):]):
                lines.append(f"{documents.file_digest(path)}  {number}/{path.relative_to(folder)}")
    return hashlib.sha256("\n".join(lines).encode("utf-8")).hexdigest() if lines else None


@functools.lru_cache(maxsize=None)
def runtime(name, program):
    """The digest of the runtime behind a program that is only its front door, or None if this is not such a program.

    `python` and `dotnet` are small starters, and one of them is a shell script on some machines.
    """
    if name == "{python}":
        library = Path(sysconfig.get_config_var("PYTHONFRAMEWORKPREFIX") or sysconfig.get_config_var("LIBDIR") or "/nonexistent") / (sysconfig.get_config_var("LDLIBRARY") or "none")
        return _tree([Path(sysconfig.get_path("stdlib")), *([library] if library.is_file() else [])])
    if Path(name).name == "dotnet":
        listed = subprocess.run([program, "--list-runtimes"], capture_output=True, text=True, timeout=TIMEOUT_SECONDS).stdout
        return _tree([Path(folder) / version for version, folder in re.findall(r"^\S+ (\S+) \[(.+)\]$", listed, re.MULTILINE)])
    return None


class Stage:
    """A temporary folder with a copy of the listed files, and a way to run commands in it.

    A file that the manifest does not list is not there, so what the receipt names is what ran.
    protected: folders that must stay out of reach, because they hold expected answers.
    """

    def __init__(self, implementation, specification_path, protected=(), mechanism=None, keeps=False):
        """keeps: let the subject write in this folder, so that whatever it remembers between two requests shows."""
        self.keeps = keeps
        self.implementation, self.specification_path = implementation, Path(specification_path)
        self.protected = [Path(p).resolve() for p in protected]
        name, _, self.image = (mechanism or default_mechanism()).partition(":")
        if name not in ("macos-sandbox", "container", "none") or (name == "container") != bool(self.image) or (self.image and not re.fullmatch(IMAGE_NAME, self.image)):
            raise IsolationError("isolation is macos-sandbox, container:IMAGE or none")
        self.mechanism = name
        self.programs = {}
        self.policies = {}  # for each program, as (enforced, recorded)

    def __enter__(self):
        self._temporary = tempfile.TemporaryDirectory()
        self.root = Path(self._temporary.name).resolve()
        self.files = self.implementation.artifacts()
        files = {Path(os.path.normpath(self.implementation.directory / name)): digest for name, digest in self.files.items()}
        answers = {documents.file_digest(path) for folder in self.protected for path in folder.rglob("*") if path.is_file() and path.name not in ("spec.json", "spec.yaml")}
        for path in files:
            if documents.file_digest(path) in answers or any(path.resolve().is_relative_to(folder) for folder in self.protected):
                self._temporary.cleanup()
                raise IsolationError(f"the manifest lists {path.name}, which is part of the verification material")
        common = Path(os.path.commonpath([self.implementation.directory, *(path.parent for path in files)]))
        for path in files:
            target = self.root / "subject" / path.relative_to(common)
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(path, target)
            if documents.file_digest(target) != files[path]:  # the receipt has to name what runs, and that is the copy
                self._temporary.cleanup()
                raise IsolationError(f"{path.name} changed while it was being copied")
        self.work = self.root / "subject" / self.implementation.directory.relative_to(common)
        self.work.mkdir(parents=True, exist_ok=True)
        (self.root / "given").mkdir()
        (self.root / "kept").mkdir()
        given = self.root / "given" / "spec.json"
        shutil.copy(self.specification_path, given)
        self.specification = documents.digest(documents.load(given))
        if self.mechanism == "container":
            image = subprocess.run(["docker", "image", "inspect", "--format", "{{.Id}}", self.image], capture_output=True, text=True)
            if image.returncode:
                self._temporary.cleanup()
                raise IsolationError(f"the image {self.image} is not on this machine, and it is not downloaded for you")
            self.programs = {f"image {self.image}": image.stdout.strip().removeprefix("sha256:")}
        try:
            for command in ("command", "identify"):
                if command in self.implementation.manifest:
                    self._command(self.implementation.manifest[command])
            self.answers_reachable = self._can_read_answers()
        except IsolationError:
            self._temporary.cleanup()
            raise
        return self

    def _can_read_answers(self):
        """Tried, and not concluded from the name of the mechanism. True as well if the attempt itself did not work.

        `cat` runs where the subject will run. It is given the specification, which it must be able to read, and every
        file with answers, which it must not. Only the specification may come back.
        """
        folders = [*self.protected, Path(__file__).resolve().parents[1]]
        answers = [str(path) for folder in folders if folder.is_dir() for path in sorted(folder.rglob("*")) if path.is_file() and path.name not in ("spec.json", "spec.yaml") and "__pycache__" not in path.parts]
        given = "/stage/given/spec.json" if self.mechanism == "container" else str(self.root / "given" / "spec.json")
        words = ["/bin/cat", given, *answers]
        if self.mechanism == "macos-sandbox":
            if self.implementation.manifest["command"][0] not in self.policies:
                return True  # its program does not exist, so there is no policy to try
            words = [SANDBOX, "-p", self.policies[self.implementation.manifest["command"][0]][0], *words]
        ended, output = self._execute(words, b"", TIMEOUT_SECONDS)
        return output != (self.root / "given" / "spec.json").read_bytes() or not answers

    def __exit__(self, *_):
        self._temporary.cleanup()

    def facts(self):
        """What a receipt says about where the subject ran. Measured here, not reported by the subject."""
        isolated = self.mechanism != "none"
        policy = " ".join(self._container("NAME")) if self.mechanism == "container" else self.policies.get(self.implementation.manifest["command"][0], (None, None))[1]
        return {
            "mechanism": self.mechanism,
            "answersReachable": self.answers_reachable,
            "network": not isolated,
            "canWriteFiles": not isolated,
            "policySha256": hashlib.sha256(policy.encode("utf-8")).hexdigest() if policy else None,
            "programs": dict(sorted(self.programs.items())),
            "environment": ENVIRONMENT,
            "timeLimitSeconds": TIMEOUT_SECONDS,
        }

    def _program(self, name):
        """The real file behind the first word of a command, or None."""
        local = self.work / name
        found = str(local) if os.sep in name and local.is_file() else shutil.which(name)
        return Path(found) if found else None

    def _command(self, template):
        """The full command, or None if its program does not exist."""
        inside = Path("/stage") if self.mechanism == "container" else self.root
        fill = {"{python}": "python3" if self.mechanism == "container" else sys.executable, "{specification}": str(inside / "given" / "spec.json")}
        command = []
        for part in template:
            for name, value in fill.items():
                part = part.replace(name, value)
            command.append(part)
        if template[0] == "{python}" and not self.implementation.manifest["dependencyLocks"]:
            command.insert(1, "-S")  # installed packages that no lock file names are not there when it runs
        if self.mechanism == "container":
            return command
        program = self._program(command[0])
        if program is None:
            self.programs[template[0]] = None
            return None
        if template[0] not in self.programs:
            self.programs[template[0]] = documents.file_digest(program.resolve())
            behind = runtime(template[0], str(program))
            if behind:
                self.programs[f"runtime of {template[0]}"] = behind
            if "{python}" in template[0] and (environment() / "pyvenv.cfg").is_file():
                self.programs[f"settings of {template[0]}"] = hashlib.sha256(without_place((environment() / "pyvenv.cfg").read_text(encoding="utf-8")).encode("utf-8")).hexdigest()
        command[0] = str(program)
        if self.mechanism == "none":
            return command
        folders, files = {Path(folder) for folder in SYSTEM_FOLDERS} | {self.root}, []
        more = set()
        if "{python}" in template[0]:
            more.add(Path(sys.base_prefix).resolve())
            files = [environment() / "pyvenv.cfg"]  # of the environment itself nothing else, because no receipt would name it
        elif not any(program.resolve().is_relative_to(folder) for folder in folders):
            place = program.resolve().parent  # a runtime installed elsewhere, such as ~/.dotnet or a package manager's folder
            more.add(place.parent if place.name == "bin" else place)
        for folder in sorted(more):
            if Path.home().resolve().is_relative_to(folder):
                raise IsolationError(f"{folder} would have to be readable for {template[0]}, and it holds the home folder. Install the program in a folder of its own")
            if not any(folder.is_relative_to(system) for system in folders):
                self.programs[f"files beside {template[0]}"] = opened(folder)
        folders |= more
        for folder in folders:
            if '"' in str(folder) or "\\" in str(folder):
                raise IsolationError(f"the folder name {folder} cannot be used in a sandbox policy")
            for answers in self.protected:
                if answers.is_relative_to(folder):
                    raise IsolationError(f"{folder} has to be readable for {command[0]}, but the expected answers are inside it")
        listed = " ".join([*(f'(subpath "{folder}")' for folder in sorted(folders)), *(f'(literal "{file}")' for file in files)])
        writable = f'(allow file-write* (subpath "{self.root}"))' if self.keeps else ""
        packages = f'(allow file-read* (subpath "{packages_folder().resolve()}"))' if "{python}" in template[0] and self.implementation.manifest["dependencyLocks"] else ""
        # The temporary folder has a new name each time, and the environment another one in each copy. Neither is in the recorded policy.
        enforced = MACOS_POLICY.format(folders=listed, packages=packages, writable=writable)
        self.policies[template[0]] = enforced, without_place(MACOS_POLICY.format(folders=listed.replace(str(self.root), "STAGE"), packages=packages, writable=""))
        return [SANDBOX, "-p", enforced, *command]

    def _container(self, name):
        return ["docker", "run", "--rm", "-i", "--init", "--pull", "never", "--name", name, "--network", "none", "--read-only", "--cap-drop", "ALL",
                "--security-opt", "no-new-privileges", "--user", "65534:65534", "--pids-limit", "256", "--memory", "1g"]

    def run(self, template, data=b"", timeout=TIMEOUT_SECONDS):
        """Return (how it ended, standard output). It ended with "exit 0", "exit N", "signal N", "timed out" or "not started"."""
        command = self._command(template)
        return ("not started", b"") if command is None else self._execute(command, data, timeout)

    def _execute(self, command, data, timeout):
        name, environment = None, {**ENVIRONMENT, "HOME": str(self.root / "kept"), "TMPDIR": str(self.root / "kept")} if self.keeps else ENVIRONMENT
        if self.mechanism == "container":
            name = f"protabyte-{uuid.uuid4().hex}"
            settings = [part for item in ENVIRONMENT.items() for part in ("-e", "=".join(item))]
            place = Path("/stage") / self.work.relative_to(self.root)
            command = [*self._container(name), *settings, "-v", f"{self.root}:/stage:ro", "-w", str(place), self.image, *command]
            environment = None
        try:
            process = subprocess.Popen(command, cwd=self.work, env=environment, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, start_new_session=True)
        except OSError:
            return "not started", b""

        def stop():
            # The whole group, so that a child of the subject cannot keep the pipe open.
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except (ProcessLookupError, PermissionError):
                pass
            if name:
                subprocess.run(["docker", "kill", name], capture_output=True)

        received, too_much = [], threading.Event()

        def send():
            try:
                with process.stdin as pipe:
                    pipe.write(data)
            except OSError:
                pass  # it ended without reading everything, which it may

        def receive():
            size = 0
            while part := process.stdout.read1(1 << 16):
                size += len(part)
                if size > MOST_OUTPUT:
                    too_much.set()
                    return stop()
                received.append(part)

        end = time.monotonic() + timeout
        threads = [threading.Thread(target=each, daemon=True) for each in (send, receive)]
        for thread in threads:
            thread.start()
        try:
            for thread in threads:
                thread.join(max(0, end - time.monotonic()))
                if thread.is_alive():
                    raise subprocess.TimeoutExpired(command, timeout)
            process.wait(max(0.01, end - time.monotonic()))
        except subprocess.TimeoutExpired:
            stop()
            process.wait()
            for thread in threads:
                thread.join(1)  # a child that left the group can still hold the pipe. It is not waited for
            if not threads[1].is_alive():
                process.stdout.close()
            return "timed out", b""
        process.stdout.close()
        code = process.returncode
        if too_much.is_set():
            return f"signal {signal.SIGKILL.value}", b""  # stopped by the verifier, for writing more than MOST_OUTPUT
        if name and code in (125, 126, 127):  # these are the container program's own, not the subject's
            return "not started", b""
        return (f"signal {-code}" if code < 0 else f"exit {code}"), b"".join(received)
