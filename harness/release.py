"""Check freshly built packages in isolation before replacing any downloads."""
from hashlib import sha256
from pathlib import Path
import subprocess
import sys
import tarfile
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from harness import packages
from harness.packages import FILES, LINUX_LAUNCHER, NAME, RUNTIME_FILES, SOURCE_FILES, WINDOWS_LAUNCHER


def check_files(actual, expected):
    members = set(actual)
    if len(members) != len(actual):
        raise ValueError("Duplicate package entries")
    unexpected = members - set(expected)
    missing = set(expected) - members
    if unexpected or missing:
        raise ValueError(f"Unexpected files {sorted(unexpected)}, missing files {sorted(missing)}")


def check_zip(path, folder, *, source=False, portable=False):
    files = SOURCE_FILES if source else (*FILES, WINDOWS_LAUNCHER)
    if portable:
        files += tuple(f"runtime/{entry}" for entry in RUNTIME_FILES)
    elif not source:
        files += ("Setup Windows.cmd",)
    expected = [f"{NAME}/{entry}" for entry in files]
    with ZipFile(path) as archive:
        contents = archive.namelist()
        if portable:
            # Third-party libraries come from the clean MSYS2 prefix supplied by CI.
            contents = [n for n in contents if not n.startswith(f"{NAME}/runtime/") or n in expected]
        check_files(contents, expected)
        damaged = archive.testzip()
        if damaged:
            raise ValueError(f"Corrupt file {damaged}")
        # Only unpack the allowlisted app and source files for the local smoke test.
        archive.extractall(folder, members=[n for n in expected if not n.startswith(f"{NAME}/runtime/")])
    return folder / NAME


def check_linux(path, folder):
    if path.suffix == ".deb":
        subprocess.run(["dpkg-deb", "--extract", path, folder], check=True)
        root = folder / "usr/lib" / NAME
        launcher = folder / "usr/bin" / NAME
        expected = [root / entry for entry in FILES]
        expected.extend([launcher, folder / f"usr/share/applications/{NAME}.desktop"])
        check_files([p for p in folder.rglob("*") if not p.is_dir()], expected)
    else:
        root = folder / NAME
        root.mkdir()
        launcher = root / LINUX_LAUNCHER
        with tarfile.open(path) as archive:
            check_files(archive.getnames(), [f"{NAME}/{n}" for n in (*FILES, launcher.name)])
            for member in archive:
                if not member.isfile():
                    raise ValueError(f"Expected regular file {member.name}")
                target = folder / member.name
                target.parent.mkdir(parents=True, exist_ok=True)
                with archive.extractfile(member) as stream:
                    target.write_bytes(stream.read())
                target.chmod(member.mode & 0o777)
    if sys.platform != "win32" and not launcher.stat().st_mode & 0o111:
        raise ValueError(f"Launcher lacks execute permission in {path.name}")
    return root


def verify(path):
    source = path.name.endswith("-source.zip")
    with TemporaryDirectory(prefix="Tracker package ") as temp:
        folder = Path(temp)
        if path.suffix == ".zip":
            root = check_zip(path, folder, source=source, portable=path.name.endswith("-portable.zip"))
        else:
            root = check_linux(path, folder)
        for name in SOURCE_FILES if source else FILES:
            if (root / name).read_bytes() != (packages.ROOT / name).read_bytes():
                raise ValueError(f"Contents changed in {path.name} for {name}")
        for program in ("desktop.py", "tracker.py"):
            subprocess.run([sys.executable, "-B", program, "--help"], cwd=root,
                           check=True, timeout=30, stdout=subprocess.DEVNULL)
        if source:
            # A checkout can mask a missing fixture or a module left out of the ZIP.
            subprocess.run([sys.executable, "-B", "-m", "harness"], cwd=root,
                           check=True, timeout=120)


def release(output, *, deb=False, windows_runtime=None):
    output.mkdir(exist_ok=True)
    with TemporaryDirectory(dir=output) as temp:
        staging = Path(temp)
        packages.build(staging, windows_runtime=windows_runtime, deb=deb)
        suffixes = ["windows-portable.zip"] if windows_runtime else [
            "source.zip", "linux.tar.gz", "windows-setup.zip"]
        if deb:
            suffixes.append("linux.deb")
        check_files([p.name for p in staging.iterdir()], [f"{NAME}-{s}" for s in suffixes])
        for suffix in suffixes:
            path = staging / f"{NAME}-{suffix}"
            print(f"Checking {path.name}", flush=True)
            verify(path)
            digest = sha256()
            with path.open("rb") as stream:
                for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                    digest.update(chunk)
            (staging / f"{path.name}.sha256").write_text(
                f"{digest.hexdigest()}  {path.name}\n", encoding="ascii", newline="\n")
        for path in sorted(staging.iterdir()):
            path.replace(output / path.name)
            print(f"Wrote {output / path.name}")
