"""Build a candidate Windows x64 folder; fail before packaging on missing inputs."""
from __future__ import annotations

import argparse
import hashlib
import importlib.metadata
import importlib.util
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
PRIVATE_PARTS = {
    "media", "movies", "shows", "tv", "videos", "downloads", ".omega_cache",
    "thumbnails", "logs", "secrets", "cache", "caches", ".cache", "config",
    "build", "dist", ".git", ".venv", "venv", "__pycache__", "qt-resources",
}
MAX_UI_BYTES = 150 * 1024 * 1024
MAX_NATIVE_BYTES = 600 * 1024 * 1024
REVIEW_SCHEMA = 1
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


def ensure_public_asset_path(relative: Path) -> None:
    """Reject known private/runtime directories and Windows-ambiguous names."""
    for part in relative.parts:
        if (part.casefold() in PRIVATE_PARTS or part in {"", ".", ".."} or
                part.endswith((".", " ")) or
                any(c in part for c in '<>:"|?*') or
                part.split(".")[0].upper() in {"CON", "PRN", "AUX", "NUL",
                    *(f"COM{i}" for i in range(1, 10)), *(f"LPT{i}" for i in range(1, 10))}):
            raise BuildError(f"Private/runtime or unsafe asset location is not eligible: {relative.as_posix()}")


def reject_links(root: Path, relative: Path) -> None:
    # Inspect each selected component before resolving; do not follow a
    # junction or symlink to an unrelated/private directory.
    current = root
    for part in (None, *relative.parts):
        if part is not None:
            current = current / part
        if current.is_symlink() or current.is_junction():
            raise BuildError(f"Link/junction in selected input: {relative.as_posix()}")


def _asset_reference(asset_root: Path, base: Path, bundle_base: Path,
                     ref: str, suffixes: set[str]) -> tuple[Path, Path]:
    if not ref or ":" in ref or ref.startswith(("/", "\\")) or "\x00" in ref:
        raise BuildError(f"Unsupported absolute or resource reference: {ref}")
    rel = Path(ref.replace("\\", "/"))
    target = Path(os.path.normpath(bundle_base / rel))
    if target.is_absolute() or ".." in target.parts:
        raise BuildError(f"Unsafe bundled asset destination: {ref}")
    ensure_public_asset_path(target)
    reject_links(asset_root, base.relative_to(asset_root) / rel)
    source = (base / rel).resolve()
    if (not source.is_relative_to(asset_root) or not source.is_file() or
            source.suffix.lower() not in suffixes):
        raise BuildError(f"UI resource missing or outside reviewed resource tree: {ref}")
    ensure_public_asset_path(source.relative_to(asset_root))
    return target, source


def _add_asset(mapping: dict[Path, Path], target: Path, source: Path) -> None:
    for old_target, old_source in mapping.items():
        if old_target.as_posix().casefold() == target.as_posix().casefold() and (
                old_target.as_posix() != target.as_posix() or old_source != source):
            raise BuildError(f"Case-colliding UI asset destination: {target.as_posix()}")
    mapping[target] = source


def _resource_name(prefix: str, alias: str) -> str:
    # Qt prefixes and aliases are virtual paths, never filesystem locations.
    prefix = prefix.strip("/")
    if not alias or alias.startswith("/") or "\\" in alias or "\\" in prefix:
        raise BuildError("Unsupported qrc prefix or alias")
    parts = (prefix + "/" + alias if prefix else alias).split("/")
    if any(part in {"", ".", ".."} or ":" in part for part in parts):
        raise BuildError("Unsafe qrc resource name; use a simple relative alias")
    if parts[0].casefold() in {"qt", "qt-project.org"}:
        raise BuildError("Reserved Qt resource namespace")
    return ":/" + "/".join(parts)


def _qrc_inputs(asset_root: Path, descriptor: Path, target: Path,
                mapping: dict[Path, Path]) -> dict[str, Path]:
    if descriptor.stat().st_size > 1024 * 1024:
        raise BuildError("Oversized qrc descriptor")
    try:
        raw = descriptor.read_text(encoding="utf-8-sig")
        # Permit Qt Designer's ordinary <!DOCTYPE RCC>, not custom DTDs,
        # external entities, or alternate encodings that could change parsing.
        clean = re.sub(r"<!DOCTYPE[ \t]+RCC[ \t]*>", "", raw)
        if "<!DOCTYPE" in clean or "<!ENTITY" in clean:
            raise BuildError("Unsupported qrc XML declaration")
        root = ET.fromstring(raw)
    except (UnicodeError, ET.ParseError) as exc:
        raise BuildError(f"Invalid qrc descriptor: {target.as_posix()}") from exc
    if root.tag != "RCC" or set(root.attrib) - {"version"} or root.get("version", "1.0") != "1.0":
        raise BuildError("Unsupported qrc root")
    resources = {}
    for group in root:
        if group.tag != "qresource" or set(group.attrib) - {"prefix"}:
            raise BuildError("Unsupported qrc resource group (localized or custom groups require review)")
        for member in group:
            if member.tag != "file" or set(member.attrib) - {"alias"} or len(member):
                raise BuildError("Unsupported qrc file entry")
            ref = (member.text or "").strip()
            if "\\" in ref:
                raise BuildError("Use standard slash-separated qrc file names")
            asset_target, source = _asset_reference(asset_root, descriptor.parent, target.parent,
                                                    ref, IMAGE_SUFFIXES)
            virtual = _resource_name(group.get("prefix", ""), member.get("alias", ref))
            if virtual.casefold() in {name.casefold() for name in resources}:
                raise BuildError(f"Duplicate qrc resource name: {virtual}")
            _add_asset(mapping, asset_target, source)
            resources[virtual] = asset_target
    if not resources:
        raise BuildError("Empty qrc resource descriptor")
    return resources


def ui_inputs(ui: Path, *, fixture: bool = False,
              qrc_resources: dict | None = None) -> dict[Path, Path]:
    """Map original UI, explicitly declared QRC descriptors and image assets."""
    if not ui.is_file():
        raise BuildError(f"Original Qt Designer UI not found: {ui} (supply --ui)")
    reject_links(ui.parent.parent, Path(ui.parent.name) / ui.name)
    if ui.stat().st_size > MAX_UI_BYTES:
        raise BuildError("Designer UI exceeds the input size limit")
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
    asset_root = ui.parent.parent.resolve()
    base = ui.parent.resolve()
    mapping = {Path("ui/main_v2.ui"): ui.resolve()}
    groups = {}
    names = {}
    for include in root.findall(".//resources/include"):
        ref = include.get("location", "")
        target, source = _asset_reference(asset_root, base, Path("ui"), ref, {".qrc"})
        if target in groups:
            raise BuildError(f"Duplicate qrc descriptor: {ref}")
        _add_asset(mapping, target, source)
        group = _qrc_inputs(asset_root, source, target, mapping)
        for name in group:
            if name.casefold() in names:
                raise BuildError(f"Duplicate qrc resource name: {name}")
            names[name.casefold()] = name
        groups[target] = group
    refs = []
    for element in root.iter():
        if element.tag == "pixmap" or element.tag in {
            "normaloff", "normalon", "disabledoff", "disabledon", "activeoff",
            "activeon", "selectedoff", "selectedon",
        } or (element.tag == "iconset" and not list(element)):
            refs.append((element.text or "").strip())
        if element.tag == "property" and element.get("name") == "styleSheet":
            refs.extend(re.findall(r"url\(\s*['\"]?([^)'\"]+)['\"]?\s*\)", "".join(element.itertext())))
        if element.tag in {"iconset", "pixmap"} and element.get("resource"):
            target, _ = _asset_reference(asset_root, base, Path("ui"), element.get("resource"), {".qrc"})
            if target not in groups:
                raise BuildError("UI resource attribute refers to an undeclared qrc descriptor")
    for ref in filter(None, refs):
        if ref.startswith((":/", "qrc:/")):
            virtual = ref.removeprefix("qrc") if ref.startswith("qrc:/") else ref
            if names.get(virtual.casefold()) != virtual:
                raise BuildError(f"Unresolved Qt resource reference: {ref}")
            continue
        target, source = _asset_reference(asset_root, base, Path("ui"), ref, IMAGE_SUFFIXES)
        _add_asset(mapping, target, source)
    if sum(path.stat().st_size for path in mapping.values()) > MAX_UI_BYTES:
        raise BuildError("UI resources exceed the input size limit")
    if qrc_resources is not None:
        qrc_resources.update(groups)
    return mapping


def compile_qt_resources(resource_root: Path, *, fixture: bool) -> tuple[dict[Path, Path], int]:
    """Compile exact staged QRC descriptors with the PySide wheel's own rcc.exe."""
    groups = {}
    inputs = ui_inputs(resource_root / "ui/main_v2.ui", fixture=fixture, qrc_resources=groups)
    dest = resource_root / "qt-resources"
    dest.mkdir()
    generated = {}
    archives = []
    count = 0
    if groups:
        spec = importlib.util.find_spec("PySide6")
        if spec is None or not spec.origin:
            raise BuildError("Pinned PySide6 resource compiler not installed")
        package = Path(spec.origin).resolve().parent
        candidates = [package / "rcc.exe", package / "Qt/bin/rcc.exe", package / "Qt/libexec/rcc.exe"]
        compiler = next((path for path in candidates if path.is_file()), None)
        if compiler is None:
            raise BuildError("Pinned PySide6 wheel does not contain rcc.exe")
        for index, (target, resources) in enumerate(sorted(groups.items()), 1):
            descriptor = inputs[target]
            filename = f"resource-{index:03d}.rcc"
            output = dest / filename
            subprocess.run([str(compiler), "-binary", "-no-compress", "-o", str(output), str(descriptor)],
                           cwd=descriptor.parent, check=True, timeout=90)
            if not output.is_file() or not output.stat().st_size:
                raise BuildError("Qt resource compiler produced no binary resource")
            archives.append({"name": filename, "sha256": sha256(output),
                             "resources": {name: sha256(inputs[asset]) for name, asset in sorted(resources.items())}})
            generated[Path("qt-resources") / filename] = output
            count += len(resources)
    manifest = dest / "manifest.json"
    manifest.write_text(json.dumps({"schema": 1, "archives": archives}, indent=2), encoding="utf-8")
    generated[Path("qt-resources/manifest.json")] = manifest
    return generated, count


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
    if directory.is_symlink() or directory.is_junction():
        raise BuildError("Native runtime directory cannot be a link/junction")
    binaries = sorted(p for p in directory.iterdir() if p.is_file() and
                      (p.suffix.lower() == ".dll" or p.name.lower() == "ffmpeg.exe"))
    mpv = [p for p in binaries if p.name.lower() in MPV_NAMES]
    if len(mpv) != 1:
        raise BuildError("Provide exactly one supported x64 libmpv DLL in a dedicated runtime directory")
    for binary in binaries:
        if binary.is_symlink() or binary.is_junction():
            raise BuildError(f"Native binary cannot be a symlink: {binary.name}")
        if pe_machine(binary) != 0x8664:
            raise BuildError(f"Expected x64 Windows binary: {binary.name}")
    notices = sorted(p for p in directory.iterdir() if p.is_file() and
                     p.name.lower().startswith(("license", "copying", "notice")) and
                     p.suffix.lower() in {".txt", ".md", ""})
    if (not fixture and not notices) or any(p.is_symlink() or p.is_junction() for p in notices):
        raise BuildError("Provide original native runtime license/notice files alongside binaries")
    return binaries, notices


def review_records(assets: dict[Path, Path], binaries: list[Path], notices: list[Path]) -> dict:
    entries = [(f"resource/{target.as_posix()}", src) for target, src in assets.items()]
    entries += [(f"native/{src.name}", src) for src in (*binaries, *notices)]
    if len({key.casefold() for key, _ in entries}) != len(entries):
        raise BuildError("Case-colliding reviewed input names")
    if sum(src.stat().st_size for src in (*binaries, *notices)) > MAX_NATIVE_BYTES:
        raise BuildError("Native runtime exceeds the input size limit")
    records = {}
    for key, src in sorted(entries):
        before = src.stat()
        digest = sha256(src)
        after = src.stat()
        if (before.st_size, before.st_mtime_ns) != (after.st_size, after.st_mtime_ns):
            raise BuildError(f"Input changed while hashing: {key}")
        records[key] = {"bytes": after.st_size, "sha256": digest}
    return {"schema": REVIEW_SCHEMA, "kind": "omega-candidate-input-review", "files": records}


def candidate_inputs(ui: Path, native: Path):
    assets = ui_inputs(ui)
    binaries, notices = native_inputs(native)
    allowed = {*binaries, *notices}
    # The owner must provide a dedicated, flat review directory. Do not scan a
    # project root or silently ignore unreviewed extras in this directory.
    if set(native.iterdir()) != allowed:
        raise BuildError("Use a dedicated flat native runtime directory containing only required DLLs, optional FFmpeg and original notices")
    for path in allowed:
        ensure_public_asset_path(Path(path.name))
    return assets, binaries, notices


def prepare_review(ui: Path, native: Path, output: Path) -> dict:
    if output.suffix.lower() != ".json" or output.exists() or output.is_symlink():
        raise BuildError("Choose a fresh JSON review path")
    records = review_records(*candidate_inputs(ui, native))
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open("x", encoding="utf-8") as stream:
        json.dump(records, stream, indent=2)
    return records


def load_review(path: Path) -> dict:
    if not path.is_file() or path.stat().st_size > 1024 * 1024:
        raise BuildError("Review file is missing or oversized")
    def unique(items):
        result = {}
        for key, value in items:
            if key in result:
                raise BuildError("Duplicate review key")
            result[key] = value
        return result
    try:
        result = json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=unique)
        if (not isinstance(result, dict) or set(result) != {"schema", "kind", "files"} or
                type(result["schema"]) is not int or result["schema"] != REVIEW_SCHEMA or
                result["kind"] != "omega-candidate-input-review" or not isinstance(result["files"], dict)):
            raise BuildError("Unsupported review manifest")
        for key, record in result["files"].items():
            if (not isinstance(record, dict) or set(record) != {"bytes", "sha256"} or
                    type(record["bytes"]) is not int or record["bytes"] < 0 or
                    not isinstance(record["sha256"], str) or not re.fullmatch(r"[0-9a-f]{64}", record["sha256"])):
                raise BuildError("Malformed review record")
        return result
    except (UnicodeError, ValueError) as exc:
        raise BuildError("Invalid JSON input review") from exc


def stage_candidate_inputs(ui: Path, native: Path, stage: Path, approved: dict):
    """Copy only reviewed inputs to the build's disposable, isolated tree."""
    assets, binaries, notices = candidate_inputs(ui, native)
    if review_records(assets, binaries, notices) != approved:
        raise BuildError("Candidate inputs differ from approved review; inspect and prepare a new review")
    for target, src in assets.items():
        dest = stage / "resources" / target
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dest)
    native_stage = stage / "native-inputs"
    native_stage.mkdir()
    for src in (*binaries, *notices):
        shutil.copy2(src, native_stage / src.name)
    # Re-parse the copied UI and validate native PE architecture, then compare
    # every staged byte against the approved review. No original paths are passed
    # to PyInstaller for candidate resource/native inputs.
    copied = candidate_inputs(stage / "resources/ui/main_v2.ui", native_stage)
    if review_records(*copied) != approved:
        raise BuildError("Staged candidate inputs differ from approved review")
    if review_records(*candidate_inputs(ui, native)) != approved:
        raise BuildError("Original candidate inputs changed while staging; review again")
    return copied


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
          installer_output: Path | None = None, approved_review: dict | None = None) -> None:
    if fixture:
        assets = ui_inputs(ui, fixture=True)
        binaries, notices = native_inputs(native, fixture=True)
    else:
        if approved_review is None:
            raise BuildError("Candidate build requires --approved-review; prepare and inspect the input review first")
        assets, binaries, notices = candidate_inputs(ui, native)
        if review_records(assets, binaries, notices) != approved_review:
            raise BuildError("Candidate inputs differ from approved review; inspect and prepare a new review")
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
        if not fixture:
            assets, binaries, notices = stage_candidate_inputs(ui, native, root, approved_review)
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
            if fixture:
                shutil.copy2(source, staged)
            args += ["--add-data", f"{staged}{os.pathsep}{target.parent.as_posix()}"]
        generated_qt, qt_count = compile_qt_resources(root / "resources", fixture=fixture)
        for target, compiled in generated_qt.items():
            args += ["--add-data", f"{compiled}{os.pathsep}{target.parent.as_posix()}"]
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
        for target, resource in assets.items():
            if sha256(bundle / "_internal" / target) != sha256(resource):
                raise BuildError(f"UI resource changed during packaging: {target.as_posix()}")
        for target, compiled in generated_qt.items():
            if sha256(bundle / "_internal" / target) != sha256(compiled):
                raise BuildError(f"Compiled Qt resource changed during packaging: {target.as_posix()}")
        for native_file in binaries:
            if sha256(bundle / "_internal" / "native" / native_file.name) != sha256(native_file):
                raise BuildError(f"Native file changed during packaging: {native_file.name}")
        license_dir = bundle / "native-notices"
        license_dir.mkdir()
        for notice in notices:
            shutil.copy2(notice, license_dir / notice.name)
            if sha256(license_dir / notice.name) != sha256(notice):
                raise BuildError(f"Notice changed during packaging: {notice.name}")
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
        if (smoke.returncode or not result.get("passed") or not result.get("frozen") or
                result.get("fixture") != fixture or result.get("qt_resource_count") != qt_count):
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
            "compiled_qt_resources": {target.as_posix(): sha256(file) for target, file in generated_qt.items()},
            "qt_resource_count": qt_count,
            "startup_checks": startup_result,
            "recovery_checks": recovery_result,
            "backup_checks": backup_result,
            "python": sys.version.split()[0], "dependencies": dependencies,
            "inputs": {
                **{f"source/{p.relative_to(REPO).as_posix()}": sha256(stage / "omega" / p.relative_to(REPO)) for p in sources},
                **{f"resource/{p.as_posix()}": sha256(src) for p, src in assets.items()},
                **{f"native/{p.name}": sha256(p) for p in (*binaries, *notices)},
                "packaging/omega_entry.py": sha256(entry),
                "packaging/build_windows.py": sha256(Path(__file__)),
            },
            "ffmpeg_bundled": any(p.name.lower() == "ffmpeg.exe" for p in binaries),
            "exe_sha256": sha256(exe),
        }
        if not fixture:
            # Bind the build's checked inputs to the exact owner-approved review.
            manifest["approved_input_review"] = approved_review
            if review_records(assets, binaries, notices) != approved_review:
                raise BuildError("Candidate input snapshot changed during build")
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
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--check", action="store_true", help="Audit inputs without building (any OS)")
    mode.add_argument("--prepare-review", type=Path, metavar="FRESH_JSON", help="Write private input hashes for review, without building")
    mode.add_argument("--approved-review", type=Path, metavar="REVIEW_JSON", help="Approve these exact reviewed inputs for a local candidate build")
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
    try:
        if args.check:
            candidate_inputs(args.ui, args.runtime_dir)
            print("Input preflight passed; executable build and Windows runtime tests not performed.")
            return 0
        if args.prepare_review:
            report = prepare_review(args.ui, args.runtime_dir, args.prepare_review)
            print(f"Review written: {args.prepare_review} ({len(report['files'])} inputs). No executable built or files uploaded.")
            return 0
        if not args.approved_review:
            raise BuildError("Prepare and inspect an input review, then use --approved-review REVIEW_JSON")
        build(args.ui, args.runtime_dir, args.output, installer_output=args.installer_output,
              approved_review=load_review(args.approved_review))
    except (RuntimeError, OSError, subprocess.SubprocessError, importlib.metadata.PackageNotFoundError) as exc:
        print(f"BUILD FAILED: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
