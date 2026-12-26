"""Build from a private sibling configuration and preserve every run."""
import datetime
import importlib.metadata
import json
import os
from pathlib import Path
import tempfile
import subprocess
import sys
import uuid
import zipfile

import installer_windows as installer

repo = Path(__file__).resolve().parents[1]


def main():
    os.chdir(repo)
    cfg = json.loads((repo.parent / "omega-build.json").read_text(encoding="utf-8-sig"))
    if sys.version_info[:2] != (3, 12) or sys.maxsize < 2**32 or sys.platform != "win32":
        raise RuntimeError("Windows x64 Python 3.12 required")
    for line in (repo / "packaging/requirements-windows.txt").read_text().splitlines():
        if line.strip() and not line.startswith("#"):
            package, pin = line.split("==")
            if importlib.metadata.version(package) != pin:
                raise RuntimeError("Required version " + line)
    approval = Path(cfg["review"])
    if installer.digest(approval) != cfg["approval_sha256"]:
        raise RuntimeError("Approved review hash mismatch")
    head = subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip()
    state = subprocess.check_output(["git", "status", "--porcelain"], text=True)
    if state:
        raise RuntimeError("Commit reviewed source changes before building. Check git status.")
    stamp = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%d-%H%M%S")
    out = Path(cfg["output"]).resolve() / f"{stamp}-{head[:8]}-{uuid.uuid4().hex[:6]}"
    if out.is_relative_to(repo):
        raise RuntimeError("Choose a private output outside source")
    out.mkdir(parents=True)
    print("Release folder", out, flush=True)
    temp = Path(tempfile.mkdtemp(dir=repo.parent, prefix="t-"))
    env = dict(os.environ, TEMP=str(temp), TMP=str(temp), PYINSTALLER_CONFIG_DIR=str(temp / "cache"))
    for key in ("TMDB_READ_TOKEN", "TMDB_API_KEY", "PYTHONPATH", "QT_QPA_PLATFORM", "QT_SCALE_FACTOR"):
        env.pop(key, None)
    meta = dict(commit=head, dirty=bool(state), status=state.splitlines(), python=sys.version,
                approved_sha256=cfg["approval_sha256"], steps=[])
    def record():
        (out / "release.json").write_text(json.dumps(meta, indent=2))
    def run(label, *args, tests=False):
        print(label, flush=True)
        child = env.copy()
        if tests:
            child["PYTHONPATH"] = os.pathsep.join([str(repo.parent), cfg["pytest_path"]])
        log = out / (label + ".log")
        with log.open("xb") as stream:
            code = subprocess.call([sys.executable, *args], env=child, stdout=stream, stderr=subprocess.STDOUT)
        meta["steps"].append([label, code])
        record()
        if code:
            raise RuntimeError(f"{label} exited {code}. See {log}")
    builder = ["packaging/build_windows.py", "--ui", cfg["ui"], "--runtime-dir", cfg["native"]]
    run("check", *builder, "--check")
    review = out / "inputs.json"
    run("review", *builder, "--prepare-review", review)
    if json.loads(review.read_text()) != json.loads(approval.read_text()):
        raise RuntimeError("Input bytes changed. Explicit new review required.")
    run("compileall", "-m", "compileall", "-q", ".")
    run("pytest", "-m", "pytest", "-q", tests=True)
    run("unittest", "-m", "unittest", "discover", "-s", "tests", tests=True)
    archive = out / "Omega-windows-x64-candidate.zip"
    run("freeze", *builder, "--approved-review", approval, "--output", archive)
    if (subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip() != head or
            subprocess.check_output(["git", "status", "--porcelain"], text=True)):
        raise RuntimeError("Source changed during the build. Discard this run and rebuild.")
    with zipfile.ZipFile(archive) as z:
        z.extractall(out)
    bundle = out / "Omega"
    seal = json.loads((bundle / installer.SEAL).read_text())
    installer.validate_payload(bundle, seal, fixture=False)
    meta.update(release_id=seal["release_id"], portable_verified=True)
    hashes = {name: installer.digest(out / name) for name in (archive.name, "Omega/Omega.exe", "Omega/release-manifest.json")}
    meta["sha256"] = hashes
    record()
    os.environ["PATH"] = cfg.get("inno", "") + os.pathsep + os.environ["PATH"]
    try:
        installer.find_compiler()
    except installer.InstallerError:
        print("Portable only. Inno Setup 6 unavailable.")
    else:
        setup = out / "OmegaSetup.exe"
        meta["installer"] = installer.compile_installer(bundle, setup, fixture=False)
        hashes[setup.name] = installer.digest(setup)
    record()
    lines = [f"Release {seal['release_id']}", f"Source {head}", "All required checks passed"]
    lines += [f"{name} exited {code}" for name, code in meta["steps"]]
    lines += [f"{digest}  {name}" for name, digest in hashes.items()]
    if "installer" not in meta:
        lines.append("Portable only. Inno Setup 6 unavailable.")
    (out / "BUILD.txt").write_text("\n".join(lines) + "\n", encoding="utf8")
    print("Verified", seal["release_id"], out)
    if "--no-open" not in sys.argv:
        os.startfile(out)


if __name__ == "__main__":
    main()
