from __future__ import annotations

import importlib.util
import os
from pathlib import Path
import runpy
import struct
import sys
import tempfile
import unittest
import hashlib
import json
import zipfile
from unittest.mock import Mock, patch

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO.parent))
spec = importlib.util.spec_from_file_location("omega_build_test", REPO / "packaging" / "build_windows.py")
builder = importlib.util.module_from_spec(spec)
spec.loader.exec_module(builder)
collector_spec = importlib.util.spec_from_file_location("omega_ui_collector_test", REPO / "packaging" / "collect_original_ui.py")
collector = importlib.util.module_from_spec(collector_spec)
with patch.dict(sys.modules, {"build_windows": builder}):
    collector_spec.loader.exec_module(collector)

installer_spec = importlib.util.spec_from_file_location("omega_installer_test", REPO / "packaging" / "installer_windows.py")
installer = importlib.util.module_from_spec(installer_spec)
installer_spec.loader.exec_module(installer)


class WindowsPackagingTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        # Windows runners may expose TEMP through an 8.3 alias (RUNNER~1).
        # Compare canonical paths just as the packaging code does.
        self.root = Path(self.temp.name).resolve()

    def fake_ui(self, extra="", omit=""):
        folder = self.root / "ui"
        folder.mkdir(exist_ok=True)
        ui = folder / "main_v2.ui"
        widgets = "".join(f'<widget class="{cls}" name="{name}"/>' for name, cls in
                          builder.REQUIRED_WIDGETS.items() if name != omit)
        ui.write_text(f'<ui version="4.0"><widget class="QMainWindow" name="MainWindow">{widgets}{extra}</widget></ui>', encoding="utf-8")
        return ui

    def test_original_ui_absence_is_blocked(self):
        with self.assertRaisesRegex(builder.BuildError, "Original Qt Designer UI not found"):
            builder.ui_inputs(self.root / "missing.ui")

    def test_fixture_ui_cannot_pass_candidate_preflight(self):
        ui = self.fake_ui()
        ui.write_text(ui.read_text().replace('<ui version="4.0">', '<ui version="4.0"><class>OmegaPackagingProbe</class>'), encoding="utf-8")
        with self.assertRaisesRegex(builder.BuildError, "isolated"):
            builder.ui_inputs(ui)
        self.assertIn(Path("ui/main_v2.ui"), builder.ui_inputs(ui, fixture=True))
        with self.assertRaisesRegex(builder.BuildError, "isolated"):
            builder.ui_inputs(self.fake_ui(), fixture=True)

    def test_probe_can_only_return_evidence(self):
        ui = self.fake_ui()
        ui.write_text(ui.read_text().replace('<ui version="4.0">', '<ui version="4.0"><class>OmegaPackagingProbe</class>'), encoding="utf-8")
        dll = self.fake_pe("libmpv-2.dll")
        with patch.object(sys, "platform", "win32"):
            with self.assertRaisesRegex(builder.BuildError, "JSON evidence"):
                builder.build(ui, self.root, self.root / "must-not-exist.zip", fixture=True)
        self.assertFalse((self.root / "must-not-exist.zip").exists())
        self.assertTrue(dll.exists())

    def test_widget_contract_is_enforced(self):
        with self.assertRaisesRegex(builder.BuildError, "navPlayerBtn"):
            builder.ui_inputs(self.fake_ui(omit="navPlayerBtn"))

    def test_ui_only_copies_explicit_relative_assets(self):
        assets = self.root / "assets"
        assets.mkdir()
        image = assets / "cover.png"
        image.write_bytes(b"synthetic image fixture")
        ui = self.fake_ui('<property name="pixmap"><pixmap>../assets/cover.png</pixmap></property>')
        self.assertEqual(builder.ui_inputs(ui), {Path("ui/main_v2.ui"): ui, Path("assets/cover.png"): image})

    def test_ui_collector_exports_only_explicit_inputs_and_hashes(self):
        assets = self.root / "assets"
        assets.mkdir()
        image = assets / "reference.png"
        image.write_bytes(b"synthetic image bytes")
        (assets / "unrelated.png").write_bytes(b"not requested")
        (self.root / "library.json").write_text("private state must not be copied")
        ui = self.fake_ui('<property name="pixmap"><pixmap>../assets/reference.png</pixmap></property>')
        output = self.root / "ui-review.zip"
        manifest = collector.collect(ui, output)
        self.assertEqual({item["path"] for item in manifest["files"]}, {"ui/main_v2.ui", "assets/reference.png"})
        with zipfile.ZipFile(output) as z:
            self.assertEqual(set(z.namelist()), {"ui/main_v2.ui", "assets/reference.png", "ui-input-manifest.json"})
            for item in json.loads(z.read("ui-input-manifest.json"))["files"]:
                self.assertEqual(hashlib.sha256(z.read(item["path"])).hexdigest(), item["sha256"])
        with self.assertRaisesRegex(ValueError, "new ZIP"):
            collector.collect(ui, output)

    def test_ui_collector_refuses_private_runtime_assets(self):
        media = self.root / "Media"
        media.mkdir()
        (media / "cover.png").write_bytes(b"private library poster")
        ui = self.fake_ui('<property name="pixmap"><pixmap>../Media/cover.png</pixmap></property>')
        output = self.root / "must-not-exist.zip"
        with self.assertRaisesRegex(ValueError, "Private/runtime"):
            collector.collect(ui, output)
        self.assertFalse(output.exists())

    def test_absolute_asset_reference_rejected(self):
        ui = self.fake_ui('<property name="pixmap"><pixmap>C:/private/picture.png</pixmap></property>')
        with self.assertRaisesRegex(builder.BuildError, "absolute"):
            builder.ui_inputs(ui)

    def test_qrc_reference_rejected(self):
        ui = self.fake_ui()
        ui.write_text(ui.read_text().replace("</ui>", '<resources><include location="icons.qrc"/></resources></ui>'))
        with self.assertRaisesRegex(builder.BuildError, "qrc"):
            builder.ui_inputs(ui)

    def qrc_fixture(self, *, qrc_text=None, ref=":/covers/poster.png"):
        ui = self.fake_ui(f'<property name="pixmap"><pixmap resource="../resources.qrc">{ref}</pixmap></property>')
        ui.write_text(ui.read_text().replace("</ui>", '<resources><include location="../resources.qrc"/></resources></ui>'))
        qrc = self.root / "resources.qrc"
        qrc.write_text(qrc_text or '<!DOCTYPE RCC><RCC version="1.0"><qresource prefix="/covers">'
                       '<file alias="poster.png">poster.png</file></qresource></RCC>', encoding="utf-8")
        image = self.root / "poster.png"
        image.write_bytes(b"synthetic image")
        return ui, qrc, image

    def test_qrc_inputs_preserve_original_bytes_and_aliases(self):
        ui, qrc, image = self.qrc_fixture()
        original = (ui.read_bytes(), qrc.read_bytes(), image.read_bytes())
        groups = {}
        assets = builder.ui_inputs(ui, qrc_resources=groups)
        self.assertEqual(assets, {Path("ui/main_v2.ui"): ui, Path("resources.qrc"): qrc,
                                  Path("poster.png"): image})
        self.assertEqual(groups, {Path("resources.qrc"): {":/covers/poster.png": Path("poster.png")}})
        report = self.root / "review.zip"
        collector.collect(ui, report)
        with zipfile.ZipFile(report) as archive:
            self.assertEqual(archive.read("ui/main_v2.ui"), original[0])
            self.assertEqual(archive.read("resources.qrc"), original[1])
            self.assertEqual(archive.read("poster.png"), original[2])
        self.assertEqual((ui.read_bytes(), qrc.read_bytes(), image.read_bytes()), original)

    def test_qrc_root_prefix_and_qrc_url(self):
        ui, _, _ = self.qrc_fixture(
            qrc_text='<RCC><qresource prefix="/"><file>poster.png</file></qresource></RCC>',
            ref="qrc:/poster.png")
        groups = {}
        builder.ui_inputs(ui, qrc_resources=groups)
        self.assertEqual(groups[Path("resources.qrc")], {":/poster.png": Path("poster.png")})

    def test_qrc_missing_virtual_reference_rejected(self):
        ui, _, _ = self.qrc_fixture(ref=":/covers/not-present.png")
        with self.assertRaisesRegex(builder.BuildError, "Unresolved Qt resource"):
            builder.ui_inputs(ui)

    def test_qrc_path_escape_and_private_image_rejected(self):
        media = self.root / "Media"
        media.mkdir()
        (media / "private.png").write_bytes(b"private fixture")
        ui, qrc, _ = self.qrc_fixture(qrc_text='<RCC><qresource><file alias="poster.png">'
                                              'Media/private.png</file></qresource></RCC>')
        with self.assertRaisesRegex(builder.BuildError, "Private/runtime"):
            builder.ui_inputs(ui)
        qrc.write_text('<RCC><qresource><file alias="poster.png">../outside.png</file></qresource></RCC>')
        with self.assertRaisesRegex(builder.BuildError, "Unsafe bundled"):
            builder.ui_inputs(ui)

    def test_duplicate_qrc_names_and_custom_dtd_rejected(self):
        ui, qrc, _ = self.qrc_fixture(qrc_text='<RCC><qresource prefix="/covers">'
               '<file alias="poster.png">poster.png</file><file alias="POSTER.png">poster.png</file>'
               '</qresource></RCC>')
        with self.assertRaisesRegex(builder.BuildError, "Duplicate qrc"):
            builder.ui_inputs(ui)
        qrc.write_text('<!DOCTYPE RCC SYSTEM "external.dtd"><RCC><qresource><file>poster.png</file></qresource></RCC>')
        with self.assertRaisesRegex(builder.BuildError, "Unsupported qrc XML"):
            builder.ui_inputs(ui)

    def test_qrc_descriptor_and_image_bound_to_review(self):
        ui, qrc, image = self.qrc_fixture()
        native = self.root / "native"
        native.mkdir()
        self.fake_pe("libmpv-2.dll").replace(native / "libmpv-2.dll")
        (native / "LICENSE.txt").write_text("synthetic notice")
        approved = builder.prepare_review(ui, native, self.root / "review.json")
        self.assertIn("resource/resources.qrc", approved["files"])
        self.assertIn("resource/poster.png", approved["files"])
        staged = builder.stage_candidate_inputs(ui, native, self.root / "stage", approved)
        self.assertEqual(staged[0][Path("resources.qrc")].read_bytes(), qrc.read_bytes())
        qrc.write_text(qrc.read_text() + "\n")
        with self.assertRaisesRegex(builder.BuildError, "differ from approved"):
            builder.stage_candidate_inputs(ui, native, self.root / "second-stage", approved)

    def fake_pe(self, name, machine=0x8664):
        binary = self.root / name
        data = bytearray(0x86)
        data[:2] = b"MZ"
        struct.pack_into("<I", data, 0x3C, 0x80)
        data[0x80:0x84] = b"PE\x00\x00"
        struct.pack_into("<H", data, 0x84, machine)
        binary.write_bytes(data)
        return binary

    def test_x64_runtime_and_notice_allowlist(self):
        dll = self.fake_pe("libmpv-2.dll")
        ffmpeg = self.fake_pe("ffmpeg.exe")
        notice = self.root / "LICENSE.txt"
        notice.write_text("Synthetic test notice", encoding="utf-8")
        (self.root / "not-for-bundle.json").write_text("{}")
        binaries, notices = builder.native_inputs(self.root)
        self.assertEqual(set(binaries), {dll, ffmpeg})
        self.assertEqual(notices, [notice])

    def test_wrong_arch_and_duplicate_native_rejected(self):
        dll = self.fake_pe("libmpv-2.dll", 0x14C)
        with self.assertRaisesRegex(builder.BuildError, "x64"):
            builder.native_inputs(self.root)
        dll.unlink()
        self.fake_pe("libmpv-2.dll")
        self.fake_pe("mpv-2.dll")
        with self.assertRaisesRegex(builder.BuildError, "exactly one"):
            builder.native_inputs(self.root)

    def test_native_notices_required(self):
        self.fake_pe("libmpv-2.dll")
        with self.assertRaisesRegex(builder.BuildError, "license"):
            builder.native_inputs(self.root)

    def test_frozen_paths_separate_runtime_and_resources(self):
        resources = self.root / "install" / "_internal"
        local = self.root / "local"
        with patch.object(sys, "frozen", True, create=True), patch.object(sys, "_MEIPASS", str(resources), create=True), patch.dict(os.environ, {"LOCALAPPDATA": str(local)}):
            paths = runpy.run_path(str(REPO / "paths.py"))
        self.assertEqual(paths["APP_ROOT"], local / "Omega")
        self.assertEqual(paths["UI_PATH"], resources / "ui" / "main_v2.ui")
        self.assertEqual(paths["NATIVE_DIR"], resources / "native")
        self.assertFalse(paths["MEDIA_DIR"].is_relative_to(resources))

    def test_entry_test_mode_does_not_import_omega_paths_before_isolation(self):
        with patch.dict(sys.modules), patch.dict(os.environ, {"TMDB_READ_TOKEN": "synthetic-token"}):
            sys.modules.pop("omega.paths", None)
            entry = runpy.run_path(str(REPO / "packaging" / "omega_entry.py"))
            self.assertNotIn("omega.paths", sys.modules)
            entry["configure_test_environment"](self.root)
            for variable in ("LOCALAPPDATA", "APPDATA", "USERPROFILE", "HOME"):
                self.assertEqual(os.environ[variable], str(self.root))
            self.assertNotIn("TMDB_READ_TOKEN", os.environ)
            self.assertEqual(os.environ["QT_QPA_PLATFORM"], "offscreen")

    def test_startup_wait_reports_timeout_and_callback_error(self):
        entry = runpy.run_path(str(REPO / "packaging" / "omega_entry.py"))
        app = Mock()
        entry["wait_for"](app, lambda: True, "observed", [])
        app.processEvents.assert_called_once()
        with self.assertRaisesRegex(RuntimeError, "Timed out: pending"):
            entry["wait_for"](app, lambda: False, "pending", [], timeout=0)
        with self.assertRaisesRegex(RuntimeError, "synthetic callback error"):
            entry["wait_for"](app, lambda: True, "observed", ["synthetic callback error"])

    def fake_bundle(self, *, fixture=True):
        bundle = self.root / "bundle"
        bundle.mkdir()
        internal = bundle / "_internal"
        internal.mkdir()
        if fixture:
            (internal / "PACKAGING_PROBE_ONLY").write_text("synthetic fixture")
        exe = bundle / ("OmegaPackagingProbe.exe" if fixture else "Omega.exe")
        exe.write_bytes(b"synthetic exe bytes")
        checks = {"passed": True, "fixture": fixture, "frozen": True, "qt_resource_count": 0}
        resource_manifest = internal / "qt-resources/manifest.json"
        resource_manifest.parent.mkdir()
        resource_manifest.write_text('{"schema":1,"archives":[]}', encoding="utf-8")
        manifest = {
            "fixture": fixture, "exe_sha256": installer.digest(exe),
            "runtime_checks": checks, "startup_checks": checks, "recovery_checks": checks, "backup_checks": checks,
            "normal_startup_refused": fixture,
            "compiled_qt_resources": {"qt-resources/manifest.json": installer.digest(resource_manifest)},
            "qt_resource_count": 0,
        }
        if not fixture:
            ui = internal / "ui/main_v2.ui"
            ui.parent.mkdir()
            ui.write_bytes(b"synthetic reviewed UI")
            native = internal / "native/libmpv-2.dll"
            native.parent.mkdir()
            native.write_bytes(b"synthetic reviewed native binary")
            approval = builder.review_records({Path("ui/main_v2.ui"): ui}, [native], [])
            manifest["approved_input_review"] = approval
            manifest["inputs"] = {key: value["sha256"] for key, value in approval["files"].items()}
        (bundle / "build-manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
        return bundle

    def test_installer_seal_rejects_modified_and_extra_payload(self):
        bundle = self.fake_bundle()
        seal = installer.seal_bundle(bundle, fixture=True)
        installer.validate_payload(bundle, seal, fixture=True)
        with self.assertRaisesRegex(installer.InstallerError, "already exists"):
            installer.seal_bundle(bundle, fixture=True)
        extra = bundle / "extra.txt"
        extra.write_text("unexpected")
        with self.assertRaisesRegex(installer.InstallerError, "inventory/hash"):
            installer.validate_payload(bundle, seal, fixture=True)
        extra.unlink()
        (bundle / "OmegaPackagingProbe.exe").write_bytes(b"altered")
        with self.assertRaisesRegex(installer.InstallerError, "inventory/hash"):
            installer.validate_payload(bundle, seal, fixture=True)

    def test_installer_rejects_fixture_as_candidate_or_wrong_destination(self):
        bundle = self.fake_bundle()
        seal = installer.seal_bundle(bundle, fixture=True)
        with self.assertRaisesRegex(installer.InstallerError, "type mismatch"):
            installer.validate_payload(bundle, seal, fixture=False)
        with self.assertRaisesRegex(installer.InstallerError, "dedicated test root"):
            installer.render_script(bundle, self.root / "Setup.exe", seal, fixture=True)
        script = installer.render_script(bundle, self.root / "Setup.exe", seal, fixture=True,
                                         fixture_root=self.root / "isolated")
        self.assertIn("PrivilegesRequired=lowest", script)
        self.assertIn("AppId=OmegaPackagingProbe-" + seal["release_id"], script)
        self.assertIn("DirExists(WizardDirValue)", script)
        self.assertNotIn("[UninstallDelete]", script)
        self.assertNotIn("[Run]", script)

    def test_candidate_installer_uses_separate_per_release_program_directory(self):
        bundle = self.fake_bundle(fixture=False)
        seal = installer.seal_bundle(bundle, fixture=False)
        script = installer.render_script(bundle, self.root / "Setup.exe", seal, fixture=False)
        self.assertIn(r"{localappdata}\Programs\Omega\releases" + "\\" + seal["release_id"], script)
        self.assertIn("UsePreviousAppDir=no", script)
        self.assertIn("CloseApplications=no", script)
        self.assertNotIn("PACKAGING_PROBE_ONLY", script)
        self.assertNotIn("[UninstallDelete]", script)

    def reviewed_inputs(self):
        ui = self.fake_ui('<property name="pixmap"><pixmap>../assets/reference.png</pixmap></property>')
        image = self.root / "assets/reference.png"
        image.parent.mkdir()
        image.write_bytes(b"synthetic reference")
        native = self.root / "native"
        native.mkdir()
        self.fake_pe("libmpv-2.dll").replace(native / "libmpv-2.dll")
        (native / "LICENSE.txt").write_text("synthetic notice", encoding="utf-8")
        return ui, image, native

    def test_review_exact_inputs_and_staging(self):
        ui, image, native = self.reviewed_inputs()
        report = self.root / "review.json"
        approved = builder.prepare_review(ui, native, report)
        self.assertEqual(approved, builder.load_review(report))
        self.assertEqual(set(approved["files"]), {"resource/ui/main_v2.ui", "resource/assets/reference.png",
                                                 "native/libmpv-2.dll", "native/LICENSE.txt"})
        self.assertNotIn(str(self.root), report.read_text(encoding="utf-8"))
        with self.assertRaisesRegex(builder.BuildError, "fresh JSON"):
            builder.prepare_review(ui, native, report)
        staged = builder.stage_candidate_inputs(ui, native, self.root / "stage", approved)
        self.assertEqual(builder.review_records(*staged), approved)
        self.assertEqual(image.read_bytes(), b"synthetic reference")
        self.assertTrue(all(src.is_relative_to(self.root / "stage") for src in
                            (*staged[0].values(), *staged[1], *staged[2])))

    def test_changed_reviewed_asset_or_native_refuses_stage(self):
        ui, image, native = self.reviewed_inputs()
        approved = builder.prepare_review(ui, native, self.root / "review.json")
        image.write_bytes(b"changed resource")
        with self.assertRaisesRegex(builder.BuildError, "differ from approved"):
            builder.stage_candidate_inputs(ui, native, self.root / "stage", approved)
        self.assertFalse((self.root / "stage").exists())
        image.write_bytes(b"synthetic reference")
        (native / "LICENSE.txt").write_text("changed notice", encoding="utf-8")
        with self.assertRaisesRegex(builder.BuildError, "differ from approved"):
            builder.stage_candidate_inputs(ui, native, self.root / "stage", approved)

    def test_tampered_stage_refuses_build(self):
        ui, image, native = self.reviewed_inputs()
        approved = builder.prepare_review(ui, native, self.root / "review.json")
        original_copy = builder.shutil.copy2
        def corrupt(src, dest):
            result = original_copy(src, dest)
            if Path(dest).name == "reference.png":
                Path(dest).write_bytes(b"forged")
            return result
        with patch.object(builder.shutil, "copy2", side_effect=corrupt):
            with self.assertRaisesRegex(builder.BuildError, "Staged candidate inputs differ"):
                builder.stage_candidate_inputs(ui, native, self.root / "stage", approved)
        self.assertEqual(image.read_bytes(), b"synthetic reference")

    def test_candidate_direct_build_requires_review(self):
        ui, _, native = self.reviewed_inputs()
        with self.assertRaisesRegex(builder.BuildError, "requires --approved-review"):
            builder.build(ui, native, self.root / "candidate.zip")
        self.assertFalse((self.root / "candidate.zip").exists())

    def test_extra_native_input_requires_dedicated_review_folder(self):
        ui, _, native = self.reviewed_inputs()
        (native / "private.json").write_text("synthetic data")
        with self.assertRaisesRegex(builder.BuildError, "dedicated flat"):
            builder.prepare_review(ui, native, self.root / "review.json")
        self.assertFalse((self.root / "review.json").exists())

    def test_direct_builder_blocks_private_asset(self):
        folder = self.root / "Media"
        folder.mkdir()
        (folder / "poster.png").write_bytes(b"synthetic private image")
        ui = self.fake_ui('<property name="pixmap"><pixmap>../Media/poster.png</pixmap></property>')
        with self.assertRaisesRegex(builder.BuildError, "Private/runtime"):
            builder.ui_inputs(ui)

    def test_windows_separators_and_case_collision(self):
        folder = self.root / "assets"
        folder.mkdir()
        (folder / "reference.png").write_bytes(b"synthetic image")
        ui = self.fake_ui('<property name="pixmap"><pixmap>..\\assets\\reference.png</pixmap></property>')
        self.assertIn(Path("assets/reference.png"), builder.ui_inputs(ui))
        # On Windows both spellings name the same file; on case-sensitive
        # hosts create the second file, but the package destination collides.
        (folder / "REFERENCE.png").write_bytes(b"synthetic image")
        ui = self.fake_ui('<property name="pixmap"><pixmap>../assets/reference.png</pixmap></property>'
                          '<property name="pixmap"><pixmap>../assets/REFERENCE.png</pixmap></property>')
        with self.assertRaisesRegex(builder.BuildError, "Case-colliding"):
            builder.ui_inputs(ui)

    def test_installer_rejects_reviewed_payload_mismatch_even_when_resealed(self):
        bundle = self.fake_bundle(fixture=False)
        (bundle / "_internal/ui/main_v2.ui").write_bytes(b"altered")
        with self.assertRaisesRegex(installer.InstallerError, "differs from approved"):
            installer.seal_bundle(bundle, fixture=False)

    def test_duplicate_review_keys_rejected(self):
        path = self.root / "review.json"
        path.write_text('{"schema":1,"schema":1,"kind":"omega-candidate-input-review","files":{}}')
        with self.assertRaisesRegex(builder.BuildError, "Duplicate review key"):
            builder.load_review(path)

    def test_source_runtime_root_unchanged(self):
        from omega.paths import APP_ROOT
        from omega.library.manager import LibraryPaths
        self.assertEqual(APP_ROOT, REPO.parent)
        self.assertEqual(LibraryPaths.from_here().project_root, APP_ROOT)

    def test_packaging_excludes_private_state_and_backups(self):
        paths = {p.relative_to(REPO).as_posix() for p in builder.source_inputs()}
        self.assertIn("player/controller.py", paths)
        self.assertNotIn("player/controller_v2_pre_skeleton_rebuild.py", paths)
        self.assertNotIn("player/controller_polished_ui_final.py", paths)
        self.assertTrue(all(p.endswith(".py") and not p.startswith("tests/") for p in paths))


if __name__ == "__main__":
    unittest.main()
