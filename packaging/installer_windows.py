"""Seal a verified frozen bundle and compile a per-user, side-by-side Inno Setup installer."""
from __future__ import annotations

import ctypes
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import uuid
import time


class InstallerError(RuntimeError):
    pass


SEAL = "release-manifest.json"


def digest(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def inventory(bundle: Path) -> dict[str, str]:
    files = {}
    seen = set()
    for path in sorted(bundle.rglob("*")):
        if path.is_symlink() or path.is_junction():
            raise InstallerError(f"Links are not valid package inputs: {path.name}")
        if not path.is_file():
            continue
        name = path.relative_to(bundle).as_posix()
        if name == SEAL:
            continue
        if name.casefold() in seen:
            raise InstallerError(f"Case-colliding package inputs: {name}")
        seen.add(name.casefold())
        files[name] = digest(path)
    return files


def release_id(files: dict[str, str], fixture: bool) -> str:
    h = hashlib.sha256(json.dumps(files, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    return ("probe-" if fixture else "candidate-") + h[:16]


def seal_bundle(bundle: Path, *, fixture: bool) -> dict:
    """Record exact payload bytes; a hash is integrity evidence, not a signature."""
    if (bundle / SEAL).exists():
        raise InstallerError("Release manifest already exists; do not reseal a changed bundle")
    files = inventory(bundle)
    seal = {"schema": 1, "fixture": fixture, "release_id": release_id(files, fixture),
            "files": files}
    validate_payload(bundle, seal, fixture=fixture)
    (bundle / SEAL).write_text(json.dumps(seal, indent=2), encoding="utf-8")
    return seal


def validate_payload(bundle: Path, seal: dict, *, fixture: bool) -> None:
    if seal.get("schema") != 1 or seal.get("fixture") is not fixture:
        raise InstallerError("Release manifest type mismatch")
    files = inventory(bundle)
    if files != seal.get("files") or release_id(files, fixture) != seal.get("release_id"):
        raise InstallerError("Release inventory/hash mismatch")
    marker = "_internal/PACKAGING_PROBE_ONLY"
    product = "OmegaPackagingProbe" if fixture else "Omega"
    if (marker in files) != fixture or f"{product}.exe" not in files:
        raise InstallerError("Fixture marker or executable mismatch")
    try:
        build = json.loads((bundle / "build-manifest.json").read_text(encoding="utf-8"))
        if (build["fixture"] is not fixture or build["exe_sha256"] != files[f"{product}.exe"] or
                not all(build[key]["passed"] is True and build[key]["fixture"] is fixture and
                        build[key]["frozen"] is True for key in ("runtime_checks", "startup_checks")) or
                build["recovery_checks"]["passed"] is not True or
                build["recovery_checks"]["frozen"] is not True or
                build["recovery_checks"]["fixture"] is not fixture or
                build["backup_checks"]["passed"] is not True or
                build["backup_checks"]["frozen"] is not True or
                build["backup_checks"]["fixture"] is not fixture):
            raise InstallerError("Unqualified bundle")
        compiled = build["compiled_qt_resources"]
        count = build["qt_resource_count"]
        if (not isinstance(compiled, dict) or "qt-resources/manifest.json" not in compiled or
                type(count) is not int or count < 0 or build["runtime_checks"]["qt_resource_count"] != count or
                any(not re.fullmatch(r"qt-resources/(?:manifest\.json|resource-[0-9]{3,}\.rcc)", name)
                    or files.get("_internal/" + name) != digest for name, digest in compiled.items()) or
                set("_internal/" + name for name in compiled) !=
                {name for name in files if name.startswith("_internal/qt-resources/")}):
            raise InstallerError("Compiled Qt resource evidence or payload mismatch")
        if not fixture:
            review = build["approved_input_review"]
            approved = review["files"]
            recorded = {key: value for key, value in build["inputs"].items()
                        if key.startswith(("resource/", "native/"))}
            if (type(review["schema"]) is not int or review["schema"] != 1 or
                    review["kind"] != "omega-candidate-input-review" or not isinstance(approved, dict) or
                    "resource/ui/main_v2.ui" not in approved or
                    set(recorded) != set(approved)):
                raise InstallerError("Missing or mismatched approved candidate input review")
            for logical, record in approved.items():
                relative = logical.split("/", 1)[1]
                if logical.startswith("resource/"):
                    possible = ("_internal/" + relative,)
                else:
                    possible = ("_internal/native/" + relative, "native-notices/" + relative)
                matches = [name for name in possible if name in files]
                if (len(matches) != 1 or recorded[logical] != record["sha256"] or
                        files[matches[0]] != record["sha256"] or
                        type(record["bytes"]) is not int or
                        (bundle / matches[0]).stat().st_size != record["bytes"]):
                    raise InstallerError("Candidate payload differs from approved input review")
        if fixture and build.get("normal_startup_refused") is not True:
            raise InstallerError("Fixture did not refuse normal launch")
    except (OSError, KeyError, TypeError, ValueError) as exc:
        raise InstallerError("Missing or invalid build qualification manifest") from exc


def find_compiler() -> Path:
    known = Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")) / "Inno Setup 6" / "ISCC.exe"
    if known.is_file():
        return known
    found = shutil.which("ISCC.exe")
    if found:
        return Path(found)
    raise InstallerError("Inno Setup 6 compiler ISCC.exe is required")


def inno_literal(value: str) -> str:
    # Inno expands braces; keep paths literal. Do not allow data to inject script lines.
    if any(char in value for char in ('"', "\r", "\n", "'")):
        raise InstallerError("Unsupported character in installer source path")
    return value.replace("{", "{{")


def render_script(bundle: Path, output: Path, seal: dict, *, fixture: bool,
                  fixture_root: Path | None = None) -> str:
    rid = seal["release_id"]
    if not re.fullmatch(r"(?:probe|candidate)-[0-9a-f]{16}", rid):
        raise InstallerError("Invalid release ID")
    if (fixture_root is not None) != fixture or rid.startswith("probe-") != fixture:
        raise InstallerError("Fixture installer must have a dedicated test root")
    product = "OmegaPackagingProbe" if fixture else "Omega"
    label = f"{product} {rid}"
    if fixture:
        destination = inno_literal(str(fixture_root / "Programs" / product / "releases" / rid))
    else:
        destination = r"{localappdata}\Programs\Omega\releases" + "\\" + rid
    maintenance_icon = "" if fixture else (
        f'Name: "{{userprograms}}\\{product}\\{label} Data Maintenance"; '
        f'Filename: "{{app}}\\{product}.exe"; Parameters: "--maintenance"; WorkingDir: "{{app}}"\n'
    )
    return f"""[Setup]
AppId={product}-{rid}
AppName={label}
AppVersion={rid}
DefaultDirName={destination}
UsePreviousAppDir=no
DisableDirPage=yes
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
CloseApplications=no
RestartApplications=no
OutputDir={inno_literal(str(output.parent))}
OutputBaseFilename={output.stem}
Compression=lzma2/fast
SolidCompression=yes
UninstallDisplayIcon={{app}}\\{product}.exe
[Files]
Source: "{inno_literal(str(bundle))}\\*"; DestDir: "{{app}}"; Flags: recursesubdirs createallsubdirs ignoreversion
[Icons]
Name: "{{userprograms}}\\{product}\\{label}"; Filename: "{{app}}\\{product}.exe"; WorkingDir: "{{app}}"
{maintenance_icon}[Code]
function PrepareToInstall(var NeedsRestart: Boolean): String;
begin
  Result := '';
  if CompareText(ExpandFileName(WizardDirValue), ExpandFileName(ExpandConstant('{destination}'))) <> 0 then
    Result := 'Installation must use the dedicated release directory.'
  else if DirExists(WizardDirValue) then
    Result := 'This release directory already exists. Uninstall that release before reinstalling.';
end;
"""


def compile_installer(bundle: Path, output: Path, *, fixture: bool,
                      fixture_root: Path | None = None) -> dict:
    if sys.platform != "win32":
        raise InstallerError("Inno Setup requires Windows")
    if output.exists() or output.suffix.lower() != ".exe" or not re.fullmatch(r"[A-Za-z0-9_-]+", output.stem):
        raise InstallerError("Choose a fresh .exe installer output")
    seal = json.loads((bundle / SEAL).read_text(encoding="utf-8"))
    validate_payload(bundle, seal, fixture=fixture)
    compiler = find_compiler()
    script = output.parent / (output.stem + ".iss")
    script.write_text(render_script(bundle, output, seal, fixture=fixture,
                                    fixture_root=fixture_root), encoding="utf-8-sig")
    process = subprocess.run([str(compiler), str(script)], check=False, timeout=240,
                             stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                             encoding="utf-8", errors="replace")
    if process.returncode or not output.is_file():
        raise InstallerError(f"Inno Setup compilation failed: {process.stdout[-5000:]}")
    return {"release_id": seal["release_id"], "setup_sha256": digest(output),
            "compiler_sha256": digest(compiler),
            "compiler_banner": process.stdout.splitlines()[:5]}


def run_setup(path: Path, *args: str, expected_success: bool = True) -> None:
    process = subprocess.run([str(path), "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", *args],
                             check=False, timeout=90)
    if (process.returncode == 0) != expected_success:
        raise InstallerError(f"Unexpected installer exit {process.returncode}: {path.name}")


def installed_payload_matches(installed: Path, seal: dict) -> None:
    actual = {p.relative_to(installed).as_posix(): digest(p) for p in installed.rglob("*")
              if p.is_file() and not (p.parent == installed and re.fullmatch(r"unins\d+\.(?:exe|dat|msg)", p.name, re.I))}
    expected = dict(seal["files"])
    expected[SEAL] = digest(installed / SEAL)
    if actual != expected or json.loads((installed / SEAL).read_text(encoding="utf-8")) != seal:
        raise InstallerError("Installed payload differs from sealed build")


def run_installed_probe(installed: Path, report: Path, env: dict) -> None:
    exe = installed / "OmegaPackagingProbe.exe"
    p = subprocess.run([str(exe), "--startup-test", str(report)], cwd=report.parent, env=env,
                       timeout=120, check=False)
    result = json.loads(report.read_text(encoding="utf-8")) if report.is_file() else {}
    if p.returncode or result.get("passed") is not True or result.get("fixture") is not True:
        raise InstallerError(f"Installed probe failed startup: {result}")
    refusal = subprocess.run([str(exe)], cwd=report.parent, env=env, timeout=20, check=False)
    if refusal.returncode != 64:
        raise InstallerError("Installed probe did not refuse normal launch")


def uninstall_probe(installed: Path) -> None:
    uninstallers = list(installed.glob("unins*.exe"))
    if len(uninstallers) != 1:
        raise InstallerError("Expected one release-specific uninstaller")
    run_setup(uninstallers[0])
    deadline = time.monotonic() + 15
    while installed.exists() and time.monotonic() < deadline:
        time.sleep(0.1)
    if installed.exists():
        raise InstallerError("Uninstaller left the release directory behind")


def check_install_registration(seal: dict, expected: bool) -> None:
    """Observe per-user uninstall registration and the release-specific shortcut."""
    import winreg

    rid = seal["release_id"]
    key = r"Software\Microsoft\Windows\CurrentVersion\Uninstall" + "\\OmegaPackagingProbe-" + rid + "_is1"
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key, 0, winreg.KEY_READ | winreg.KEY_WOW64_64KEY):
            registered = True
    except FileNotFoundError:
        registered = False
    buffer = ctypes.create_unicode_buffer(32768)
    # CSIDL_PROGRAMS: current user's Start Menu Programs folder.
    if ctypes.windll.shell32.SHGetFolderPathW(None, 2, None, 0, buffer) != 0:
        raise InstallerError("Cannot resolve current user's Start Menu")
    shortcut = Path(buffer.value) / "OmegaPackagingProbe" / f"OmegaPackagingProbe {rid}.lnk"
    if registered != expected or shortcut.is_file() != expected:
        raise InstallerError(f"Unexpected uninstall registration or Start Menu shortcut for {rid}")


def qualify_cross_release_lock(first: Path, second: Path, env: dict) -> None:
    """Use two actual installed executable paths against one isolated state root."""
    with tempfile.TemporaryDirectory(prefix="omega-runtime-probe-") as directory:
        fixture = Path(directory).resolve()
        token = uuid.uuid4().hex
        (fixture / "authorization").write_text(token, encoding="ascii")
        child_env = dict(env, OMEGA_RUNTIME_PROBE_ROOT=str(fixture), OMEGA_RUNTIME_PROBE_TOKEN=token)
        journal = fixture / "OmegaTest" / "runtime" / "session.json"
        a = first / "OmegaPackagingProbe.exe"
        b = second / "OmegaPackagingProbe.exe"
        owner = subprocess.Popen([str(a), "--runtime-probe", "hold"], cwd=fixture, env=child_env)
        try:
            deadline = time.monotonic() + 15
            while not (fixture / "holder-ready").exists():
                if owner.poll() is not None or time.monotonic() >= deadline:
                    raise InstallerError("Installed release A did not acquire the shared lock")
                time.sleep(0.05)
            state = journal.read_bytes()
            blocked = subprocess.run([str(b), "--runtime-probe", "clean"], cwd=fixture, env=child_env,
                                     check=False, timeout=20)
            if blocked.returncode != 75 or journal.read_bytes() != state:
                raise InstallerError("Installed release B did not respect release A's lock")
        finally:
            if owner.poll() is None:
                owner.kill()
            owner.wait(timeout=15)
        restarted = subprocess.run([str(b), "--runtime-probe", "clean"], cwd=fixture, env=child_env,
                                   check=False, timeout=20)
        observed = json.loads(journal.read_text(encoding="utf-8"))
        if (restarted.returncode != 0 or observed["previous_status"] != "active" or
                observed["status"] != "clean"):
            raise InstallerError("Installed release B could not recover after release A terminated")


def qualify_installer(bundle: Path, root: Path, env: dict) -> dict:
    """Actual Windows installation lifecycle, fixture only; no executable artifacts."""
    fixture_root = root / "installer-test" / "LocalAppData"
    fixture_root.mkdir(parents=True)
    data = fixture_root / "Omega"
    data.mkdir()
    sentinel = data / "synthetic-state.txt"
    sentinel.write_text("unchanged fixture user data", encoding="utf-8")
    original = digest(sentinel)
    seal_a = json.loads((bundle / SEAL).read_text(encoding="utf-8"))
    b = root / "probe-bundle-b"
    shutil.copytree(bundle, b)
    (b / SEAL).unlink()
    (b / "fixture-revision.txt").write_text("second synthetic release", encoding="utf-8")
    seal_b = seal_bundle(b, fixture=True)
    installs = []
    evidence = []
    checks = []
    for index, (payload, seal) in enumerate(((bundle, seal_a), (b, seal_b)), 1):
        setup = root / f"ProbeSetup{index}.exe"
        info = compile_installer(payload, setup, fixture=True, fixture_root=fixture_root)
        installed = fixture_root / "Programs" / "OmegaPackagingProbe" / "releases" / seal["release_id"]
        run_setup(setup)
        installs.append(installed)
        installed_payload_matches(installed, seal)
        check_install_registration(seal, True)
        run_installed_probe(installed, root / f"installed-startup-{index}.json", env)
        evidence.append(info)
        checks.append(f"release_{index}_installed_hashes_registration_shortcut_and_startup")
        if digest(sentinel) != original:
            raise InstallerError("Install changed independent synthetic user state")
    qualify_cross_release_lock(installs[0], installs[1], env)
    checks.append("installed_releases_share_lock_and_recover_after_forced_exit")
    # A same-release reinstall is rejected; the existing bytes may not change.
    run_setup(root / "ProbeSetup2.exe", expected_success=False)
    installed_payload_matches(installs[1], seal_b)
    checks.append("same_release_overwrite_refused")
    installed_payload_matches(installs[0], seal_a)
    checks.append("prior_release_unchanged")
    uninstall_probe(installs[1])
    check_install_registration(seal_b, False)
    check_install_registration(seal_a, True)
    installed_payload_matches(installs[0], seal_a)
    run_installed_probe(installs[0], root / "rollback-startup.json", env)
    checks.append("new_release_removed_prior_release_relaunches")
    uninstall_probe(installs[0])
    check_install_registration(seal_a, False)
    if digest(sentinel) != original:
        raise InstallerError("Uninstall changed independent synthetic user state")
    checks.append("both_releases_removed_user_data_unchanged")
    print("Windows installer lifecycle passed: install, side-by-side upgrade, overwrite refusal, rollback and uninstall.")
    return {"passed": True, "fixture": True, "checks": checks, "releases": evidence}
