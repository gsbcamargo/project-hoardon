"""Pack the community downloads from an explicit list of distributable files."""
from pathlib import Path
import shutil
import subprocess
import tarfile
from tempfile import TemporaryDirectory
from zipfile import ZipFile, ZIP_DEFLATED

from hoardon import APP_ID as NAME, APP_NAME

ROOT = Path(__file__).resolve().parents[1]
WINDOWS_LAUNCHER = "Start Project Hoardon.cmd"
LINUX_LAUNCHER = "start-hoardon.sh"
RUNTIME_FILES = ("bin/python.exe", "lib/girepository-1.0/Gtk-3.0.typelib",
                 "share/glib-2.0/schemas/gschemas.compiled")
NOTICES = ("LICENSE", "NOTICE")
FILES = (
    *NOTICES, "desktop.py", "tracker.py", "requirements.txt", "README.md", "CLI.md", "changelog.md",
    "hoardon/__init__.py",
    "hoardon/capture/__init__.py",
    "hoardon/capture/linux.py",
    "hoardon/capture/ocr.py",
    "hoardon/capture/windows.py",
    "hoardon/cli.py",
    "hoardon/combat/__init__.py",
    "hoardon/combat/events.py",
    "hoardon/combat/panel.py",
    "hoardon/combat/sessions.py",
    "hoardon/combat/skills.py",
    "hoardon/desktop.py",
    "hoardon/game/__init__.py",
    "hoardon/game/chat.py",
    "hoardon/game/paths.py",
    "hoardon/resources/__init__.py",
    "hoardon/resources/catalog.py",
    "hoardon/resources/comparisons.py",
    "hoardon/resources/harvest.py",
    "hoardon/resources/loot.py",
    "hoardon/resources/panel.py",
    "hoardon/storage.py",
    "hoardon/surveying/__init__.py",
    "hoardon/surveying/alignment.py",
    "hoardon/surveying/batch.py",
    "hoardon/surveying/inventory.py",
    "hoardon/surveying/motherlode.py",
    "hoardon/surveying/overlay.py",
    "hoardon/surveying/pickups.py",
    "hoardon/surveying/routing.py",
    "hoardon/surveying/run.py",
    "hoardon/surveying/tab.py",
)
SOURCE_FILES = (
    *FILES, WINDOWS_LAUNCHER, "Setup Windows.cmd", LINUX_LAUNCHER,
    "Dockerfile", ".dockerignore", "compose.yaml", "docker-hoardon.sh",
    "build_release.py", ".gitignore", ".github/workflows/community.yml",
    "AGENTS.MD", ".codex/config.toml", ".codex/agents/pythonic_reviewer.toml",
    ".agents/skills/natural-prose/SKILL.md",
    ".agents/skills/natural-prose/agents/openai.yaml",
    "harness/skills/natural-prose.md",
    ".agents/skills/owasp-code-review/SKILL.md",
    ".agents/skills/owasp-code-review/agents/openai.yaml",
    "harness/README.md", "harness/docker-smoke.sh", "harness/__init__.py",
    "harness/__main__.py", "harness/packages.py", "harness/release.py",
    "tests/fixtures/combat.txt",
    "tests/__init__.py",
    "tests/support.py",
    "tests/test_cli.py",
    "tests/test_combat.py",
    "tests/test_desktop.py",
    "tests/test_game.py",
    "tests/test_release.py",
    "tests/test_resources.py",
    "tests/test_surveying.py",
)


def stage(folder, launchers):
    folder.mkdir(parents=True)
    for name in (*FILES, *launchers):
        source = ROOT / name
        target = folder / name
        target.parent.mkdir(parents=True, exist_ok=True)
        if name.endswith(".cmd"):
            target.write_bytes(source.read_text(encoding="utf-8").replace("\n", "\r\n").encode("ascii"))
        elif name.endswith(".sh"):
            target.write_bytes(source.read_text(encoding="utf-8").encode("utf-8"))
            target.chmod(0o755)
        else:
            shutil.copyfile(source, target)


def windows(folder, output, runtime):
    launchers = [WINDOWS_LAUNCHER]
    if not runtime:
        launchers.append("Setup Windows.cmd")
    stage(folder, launchers)
    if runtime:
        # The portable build uses a clean UCRT64 runtime from the Windows build job.
        for filename in RUNTIME_FILES:
            if not (runtime / filename).is_file():
                raise FileNotFoundError(runtime / filename)
        for name in ("bin", "etc", "lib", "share"):
            if (runtime / name).is_dir():
                shutil.copytree(runtime / name, folder / "runtime" / name,
                                ignore=shutil.ignore_patterns("__pycache__", "*.pyc", "*.a"))
    suffix = "windows-portable" if runtime else "windows-setup"
    with ZipFile(output / f"{NAME}-{suffix}.zip", "w", ZIP_DEFLATED) as archive:
        for path in sorted(folder.rglob("*")):
            if path.is_file():
                archive.write(path, path.relative_to(folder.parent))


def source_archive(output):
    with ZipFile(output / f"{NAME}-source.zip", "w", ZIP_DEFLATED) as archive:
        for name in SOURCE_FILES:
            archive.write(ROOT / name, f"{NAME}/{name}")


def linux(folder, output):
    stage(folder, [LINUX_LAUNCHER])
    with tarfile.open(output / f"{NAME}-linux.tar.gz", "w:gz") as archive:
        for path in sorted(folder.rglob("*")):
            if not path.is_file():
                continue
            info = archive.gettarinfo(str(path), arcname=f"{NAME}/{path.relative_to(folder).as_posix()}")
            info.uid = info.gid = 0
            info.uname = info.gname = "root"
            with path.open("rb") as source:
                archive.addfile(info, source)


def debian(package, output):
    stage(package / "usr/lib" / NAME, [])
    control = package / "DEBIAN/control"
    control.parent.mkdir(parents=True)
    control.write_text(f"""Package: {NAME}
Version: 0.1.0~preview4
Section: games
Priority: optional
Architecture: all
Maintainer: Local build <tracker@localhost>
Depends: python3 (>= 3.10), python3-gi, python3-gi-cairo, python3-cairo, gir1.2-gtk-3.0
Recommends: xdotool
Description: {APP_NAME} combat, loot and survey tracker for Project Gorgon
""", encoding="utf-8")
    launcher = package / "usr/bin" / NAME
    launcher.parent.mkdir(parents=True)
    launcher.write_text(f'#!/bin/sh\nexec /usr/bin/python3 -B /usr/lib/{NAME}/desktop.py "$@"\n')
    launcher.chmod(0o755)
    menu = package / "usr/share/applications" / f"{NAME}.desktop"
    menu.parent.mkdir(parents=True)
    menu.write_text(f"""[Desktop Entry]
Name={APP_NAME}
Type=Application
Exec={NAME}
Icon=applications-games
Terminal=false
Categories=Game;
""", encoding="utf-8")
    subprocess.run(["dpkg-deb", "--root-owner-group", "--build", str(package),
                    str(output / f"{NAME}-linux.deb")], check=True)


def build(output, *, windows_runtime=None, deb=False):
    output.mkdir(exist_ok=True)
    with TemporaryDirectory() as temp:
        root = Path(temp)
        windows(root / "windows" / NAME, output, windows_runtime)
        if not windows_runtime:
            source_archive(output)
            linux(root / "linux" / NAME, output)
        if deb:
            debian(root / "package", output)
