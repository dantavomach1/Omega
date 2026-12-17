"""Build a candidate Windows x64 folder; fail before packaging on missing inputs."""
from __future__ import annotations

import argparse
import hashlib
import importlib.metadata
import json
import os
from pathlib import Path
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
import zipfile

REPO = Path(__file__).resolve().parents[1]
PACKAGE_DIRS = ("app", "library", "player", "shuffle", "ui", "widgets")
ROOT_MODULES = ("__init__.py", "main.py", "home_cinema.py", "media_scan.py",
                "paths.py", "sources.py", "theme.py", "ui_loader.py", "utils.py")
EXCLUDED = {"controller_polished_ui_final.py", "controller_v2_pre_skeleton_rebuild.py"}
MPV_NAMES = {"mpv-1.dll", "mpv-2.dll", "libmpv-1.dll", "libmpv-2.dll", "mpv.dll", "libmpv.dll"}
REQUIRED_WIDGETS = {
    "pages": "QStackedWidget", "homePage": "QWidget", "playerPage": "QWidget",
    "searchPage": "QWidget", "navHomeBtn": "QPushButton",
    "navSearchBtn": "QPushButton", "navPlayerBtn": "QPushButton",
}
IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".svg", ".ico", ".bmp", ".webp", ".gif"}


class BuildError(RuntimeError):
    pass


def sha256(file: Path) -> str:
    with file.open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


def find_ui() -> Path:
    for path in (REPO / "ui" / "main_v2.ui", REPO.parent / "ui" / "main_v2.ui"):
        if path.is_file():
            return path
    return REPO / "ui" / "main_v2.ui"


def ui_inputs(ui: Path, *, fixture: bool = False) -> dict[Path, Path]:
    """Map only the original UI and its explicitly referenced local image files."""
    if not ui.is_file():
        raise BuildError(f"Original Qt Designer UI not found: {ui} (supply --ui)")
    try:
        root = ET.parse(ui).getroot()
    except ET.ParseError as exc:
        raise BuildError(f"Invalid Qt Designer XML: {exc}") from exc
    main = root.find("widget")
    if root.tag != "ui" or main is None or main.get("class") != "QMainWindow":
        raise BuildError("Expected original QMainWindow Designer document")
    is_fixture = root.findtext("class") == "OmegaPackagingProbe"
    if is_fixture != fixture:
        raise BuildError("Packaging probe UI is isolated from candidate builds")
    classes = {w.get("name"): w.get("class") for w in root.iter("widget")}
    missing = sorted(name for name, cls in REQUIRED_WIDGETS.items() if classes.get(name) != cls)
    if missing:
        raise BuildError(f"UI contract mismatch (missing/wrong class): {', '.join(missing)}")
    # QUiLoader does not compile/register .qrc resources. Do not fake those.
    if root.findall(".//resources/include"):
        raise BuildError("UI references Qt .qrc resources; original resources must be audited and registered first")
    asset_root = ui.parent.parent.resolve()
    mapping = {Path("ui/main_v2.ui"): ui.resolve()}
    refs = []
    for element in root.iter():
        if element.tag == "pixmap" or element.tag in {
            "normaloff", "normalon", "disabledoff", "disabledon", "activeoff",
            "activeon", "selectedoff", "selectedon",
        } or (element.tag == "iconset" and not list(element)):
            refs.append((element.text or "").strip())
        if element.tag == "property" and element.get("name") == "styleSheet":
            refs.extend(re.findall(r"url\(\s*['\"]?([^)'\"]+)['\"]?\s*\)", "".join(element.itertext())))
    for ref in filter(None, refs):
        if ":" in ref or ref.startswith(("/", "\\")):
            raise BuildError(f"Unsupported absolute or Qt resource reference: {ref}")
        rel = Path(ref)
        source = (ui.parent / rel).resolve()
        if not source.is_relative_to(asset_root) or source.suffix.lower() not in IMAGE_SUFFIXES or not source.is_file():
            raise BuildError(f"UI image reference missing or outside reviewed resource tree: {ref}")
        target = Path("ui") / rel
        # Normalize ../assets into the package resource tree.
        target = Path(os.path.normpath(target))
        if target.is_absolute() or ".." in target.parts:
            raise BuildError(f"Unsafe bundled asset destination: {ref}")
        mapping[target] = source
    return mapping


def pe_machine(path: Path) -> int:
    try:
        with path.open("rb") as stream:
            if stream.read(2) != b"MZ":
                raise ValueError("missing MZ")
            stream.seek(0x3C)
            offset = struct.unpack("<I", stream.read(4))[0]
            stream.seek(offset)
            if stream.read(4) != b"PE\x00\x00":
                raise ValueError("missing PE")
            return struct.unpack("<H", stream.read(2))[0]
    except (OSError, struct.error, ValueError) as exc:
        raise BuildError(f"Invalid Windows binary: {path.name}: {exc}") from exc


def native_inputs(directory: Path, *, fixture: bool = False) -> tuple[list[Path], list[Path]]:
    if not directory.is_dir():
        raise BuildError(f"Native runtime directory not found: {directory} (supply --runtime-dir)")
    binaries = sorted(p for p in directory.iterdir() if p.is_file() and
                      (p.suffix.lower() == ".dll" or p.name.lower() == "ffmpeg.exe"))
    mpv = [p for p in binaries if p.name.lower() in MPV_NAMES]
    if len(mpv) != 1:
        raise BuildError("Provide exactly one supported x64 libmpv DLL in a dedicated runtime directory")
    for binary in binaries:
        if binary.is_symlink():
            raise BuildError(f"Native binary cannot be a symlink: {binary.name}")
        if pe_machine(binary) != 0x8664:
            raise BuildError(f"Expected x64 Windows binary: {binary.name}")
    notices = sorted(p for p in directory.iterdir() if p.is_file() and
                     p.name.lower().startswith(("license", "copying", "notice")) and
                     p.suffix.lower() in {".txt", ".md", ""})
    if (not fixture and not notices) or any(p.is_symlink() for p in notices):
        raise BuildError("Provide original native runtime license/notice files alongside binaries")
    return binaries, notices


def source_inputs() -> list[Path]:
    files = [REPO / f for f in ROOT_MODULES]
    for name in PACKAGE_DIRS:
        # Omega's active package is flat within each of these directories.
        files.extend(p for p in sorted((REPO / name).glob("*.py"))
                     if p.name not in EXCLUDED and not p.name.endswith("_broken_snapshot.py"))
    if not all(p.is_file() and not p.is_symlink() for p in files):
        raise BuildError("Required Omega source module missing")
    return files


def build(ui: Path, native: Path, output: Path, *, fixture: bool = False,
          installer_output: Path | None = None) -> None:
    assets = ui_inputs(ui, fixture=fixture)
    binaries, notices = native_inputs(native, fixture=fixture)
    if sys.platform != "win32" or struct.calcsize("P") != 8:
        raise BuildError("Actual Windows x64 build requires 64-bit Python on Windows")
    if fixture and output.suffix.lower() != ".json":
        raise BuildError("Probe can only write a JSON evidence file")
    if not fixture and output.suffix.lower() != ".zip":
        raise BuildError("Candidate output must be a ZIP archive")
    if installer_output is not None and (fixture or installer_output.suffix.lower() != ".exe" or installer_output.exists()):
        raise BuildError("Installer output requires a fresh candidate .exe path; probes emit JSON only")
    if output.exists():
        raise BuildError(f"Output already exists; choose a fresh filename: {output}")
    from installer_windows import seal_bundle, compile_installer, qualify_installer
    dependencies = {name: importlib.metadata.version(name) for name in (
        "PySide6", "PySide6-Essentials", "PySide6-Addons", "shiboken6",
        "python-mpv", "PyInstaller", "pyinstaller-hooks-contrib",
    )}
    sources = source_inputs()
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="omega-build-") as work:
        root = Path(work).resolve()
        product = "OmegaPackagingProbe" if fixture else "Omega"
        stage = root / "stage"
        for src in sources:
            dest = stage / "omega" / src.relative_to(REPO)
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dest)
        entry = stage / "omega_entry.py"
        shutil.copy2(REPO / "packaging" / "omega_entry.py", entry)
        args = [sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean",
                "--onedir", "--windowed", "--noupx", "--name", product,
                "--paths", str(stage), "--distpath", str(root / "dist"),
                "--workpath", str(root / "work"), "--specpath", str(root)]
        for target, source in assets.items():
            # Data name is preserved by PyInstaller, so stage it under the target name.
            staged = root / "resources" / target
            staged.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, staged)
            args += ["--add-data", f"{staged}{os.pathsep}{target.parent.as_posix()}"]
        if fixture:
            marker = root / "PACKAGING_PROBE_ONLY"
            marker.write_text("Synthetic packaging probe; no normal application launch.", encoding="utf-8")
            args += ["--add-data", f"{marker}{os.pathsep}."]
        for binary in binaries:
            args += ["--add-binary", f"{binary.resolve()}{os.pathsep}native"]
        args.append(str(entry))
        subprocess.run(args, cwd=stage, check=True)
        bundle = root / "dist" / product
        exe = bundle / f"{product}.exe"
        if pe_machine(exe) != 0x8664:
            raise BuildError("Output executable is not Windows x64")
        for native_file in binaries:
            if sha256(bundle / "_internal" / "native" / native_file.name) != sha256(native_file):
                raise BuildError(f"Native file changed during packaging: {native_file.name}")
        license_dir = bundle / "native-notices"
        license_dir.mkdir()
        for notice in notices:
            shutil.copy2(notice, license_dir / notice.name)
        report = root / "self-test.json"
        env = os.environ.copy()
        env.update({"LOCALAPPDATA": str(root / "isolated-data"), "QT_QPA_PLATFORM": "offscreen"})
        # Exercise from an unrelated working directory with a restricted PATH.
        # Runtime discovery must use only the bundle plus Windows system components.
        system_root = Path(os.environ.get("SystemRoot", r"C:\Windows"))
        env["PATH"] = os.pathsep.join((str(system_root / "System32"), str(system_root)))
        smoke = subprocess.run([str(exe), "--self-test", str(report)], cwd=root, env=env,
                               check=False, timeout=120)
        if not report.is_file():
            raise BuildError(f"Frozen runtime check produced no report (exit {smoke.returncode})")
        result = json.loads(report.read_text(encoding="utf-8"))
        if smoke.returncode or not result.get("passed") or not result.get("frozen") or result.get("fixture") != fixture:
            raise BuildError(f"Frozen runtime check failed: {result.get('error', result)}")
        shutil.copy2(report, bundle / "self-test.json")
        startup_report = root / "startup-test.json"
        startup = subprocess.run([str(exe), "--startup-test", str(startup_report)], cwd=root,
                                 env=env, check=False, timeout=120)
        if not startup_report.is_file():
            raise BuildError(f"Frozen controller startup produced no report (exit {startup.returncode})")
        startup_result = json.loads(startup_report.read_text(encoding="utf-8"))
        if (startup.returncode or not startup_result.get("passed") or
                not startup_result.get("frozen") or startup_result.get("fixture") != fixture):
            raise BuildError(f"Frozen controller startup failed: {startup_result}")
        shutil.copy2(startup_report, bundle / "startup-test.json")
        recovery_report = root / "runtime-test.json"
        recovery = subprocess.run([str(exe), "--runtime-test", str(recovery_report)], cwd=root,
                                  env=env, check=False, timeout=120)
        if not recovery_report.is_file():
            raise BuildError(f"Frozen recovery check produced no report (exit {recovery.returncode})")
        recovery_result = json.loads(recovery_report.read_text(encoding="utf-8"))
        if (recovery.returncode or not recovery_result.get("passed") or
                not recovery_result.get("frozen") or recovery_result.get("fixture") != fixture):
            raise BuildError(f"Frozen recovery check failed: {recovery_result}")
        shutil.copy2(recovery_report, bundle / "runtime-test.json")
        backup_report = root / "backup-test.json"
        backup_run = subprocess.run([str(exe), "--backup-test", str(backup_report)], cwd=root,
                                    env=env, check=False, timeout=120)
        if not backup_report.is_file():
            raise BuildError(f"Frozen backup check produced no report (exit {backup_run.returncode})")
        backup_result = json.loads(backup_report.read_text(encoding="utf-8"))
        if (backup_run.returncode or not backup_result.get("passed") or
                not backup_result.get("frozen") or backup_result.get("fixture") != fixture):
            raise BuildError(f"Frozen backup check failed: {backup_result}")
        shutil.copy2(backup_report, bundle / "backup-test.json")
        manifest = {
            "status": "probe_frozen_smoke_passed" if fixture else "candidate_frozen_smoke_passed",
            "fixture": fixture,
            "qualification": "Synthetic UI only; not Omega app qualification" if fixture else "Original UI startup, profile selection, Home navigation and synthetic media decode; not full interactive playback",
            "runtime_checks": result,
            "startup_checks": startup_result,
            "recovery_checks": recovery_result,
            "backup_checks": backup_result,
            "python": sys.version.split()[0], "dependencies": dependencies,
            "inputs": {
                **{f"source/{p.relative_to(REPO).as_posix()}": sha256(p) for p in sources},
                **{f"resource/{p.as_posix()}": sha256(src) for p, src in assets.items()},
                **{f"native/{p.name}": sha256(p) for p in (*binaries, *notices)},
                "packaging/omega_entry.py": sha256(REPO / "packaging" / "omega_entry.py"),
                "packaging/build_windows.py": sha256(Path(__file__)),
            },
            "ffmpeg_bundled": any(p.name.lower() == "ffmpeg.exe" for p in binaries),
            "exe_sha256": sha256(exe),
        }
        if fixture:
            # A fixture may never produce a distributable executable archive.
            refusal = subprocess.run([str(exe)], cwd=root, env=env, check=False, timeout=20)
            if refusal.returncode != 64:
                raise BuildError(f"Probe did not refuse normal startup (exit {refusal.returncode})")
            manifest["normal_startup_refused"] = True
            (bundle / "build-manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
            seal = seal_bundle(bundle, fixture=True)
            manifest["release"] = seal
            manifest["installer_lifecycle"] = qualify_installer(bundle, root, env)
            with output.open("x", encoding="utf-8") as dest:
                json.dump(manifest, dest, indent=2)
            print("Frozen packaging probe passed; JSON evidence only, no candidate ZIP created.")
            return
        (bundle / "build-manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
        seal_bundle(bundle, fixture=False)
        setup = None
        if installer_output is not None:
            setup = root / "OmegaSetup.exe"
            installer_info = compile_installer(bundle, setup, fixture=False)
            print("Installer release: " + installer_info["release_id"])
        archive = root / "Omega-windows-x64-candidate.zip"
        with zipfile.ZipFile(archive, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as z:
            for file in sorted(bundle.rglob("*")):
                if file.is_file():
                    z.write(file, Path("Omega") / file.relative_to(bundle))
        # Publish only after all checks and archive creation succeed, never overwrite.
        with output.open("xb") as dest, archive.open("rb") as src:
            shutil.copyfileobj(src, dest)
        print(f"Candidate: {output}\nSHA256: {sha256(output)}")
        if setup is not None:
            installer_output.parent.mkdir(parents=True, exist_ok=True)
            with installer_output.open("xb") as dest, setup.open("rb") as src:
                shutil.copyfileobj(src, dest)
            print(f"Installer: {installer_output}\nSHA256: {sha256(installer_output)}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ui", type=Path, default=find_ui())
    parser.add_argument("--runtime-dir", type=Path, default=REPO.parent / "native")
    parser.add_argument("--output", type=Path, default=REPO / "dist" / "Omega-windows-x64-candidate.zip")
    parser.add_argument("--installer-output", type=Path, help="Optional verified-bundle Inno Setup candidate")
    parser.add_argument("--check", action="store_true", help="Audit inputs without building (any OS)")
    args = parser.parse_args()
    errors = []
    for check, value in ((ui_inputs, args.ui), (native_inputs, args.runtime_dir)):
        try:
            check(value)
        except BuildError as exc:
            errors.append(str(exc))
    if errors:
        for error in errors:
            print(f"BLOCKED: {error}", file=sys.stderr)
        return 2
    if args.check:
        print("Input preflight passed; executable build and Windows runtime tests not performed.")
        return 0
    try:
        build(args.ui, args.runtime_dir, args.output, installer_output=args.installer_output)
    except (RuntimeError, OSError, subprocess.SubprocessError, importlib.metadata.PackageNotFoundError) as exc:
        print(f"BUILD FAILED: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
