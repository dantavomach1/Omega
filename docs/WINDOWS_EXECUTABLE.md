# Omega Windows executable — candidate track

## WO-OMEGA-EXE-012 private updates

Use a dedicated checkout named omega. Verify the incoming branch and commit,
then fast-forward only a clean checkout. Keep the prior release folder intact.
Run Build-Omega.cmd and check BUILD.txt, release.json and the frozen reports.
Dirty or changing source stops the build. The build never deploys an update.
Keep all private toolchains, reviewed inputs and configuration outside Git.

Close Omega. Use the release-specific Data Maintenance shortcut to make and
verify a local managed-state backup. Separately preserve external artwork
and original media. After testing the new release, run its OmegaSetup.exe.
Use its versioned Start Menu shortcut. Check the installed manifest before
retargeting your own desktop shortcut. Leave older installations intact.
For rollback, close Omega and use a compatible previous Start Menu entry.
Switching executables does not undo data changes. Never restore an archive
over newer data without explicit review and an independent backup.

The guarded desktop-stress probe expects a temporary sample.mkv with two
audio tracks and subtitles, 90 seconds long, following desktop-create.
Thumbnail generation requires an external FFmpeg on PATH unless a reviewed
build explicitly includes it. The embedded Windows backend uses its own
Qt controls and skips MPV's standalone Lua UI and downloader clients.
Native crash reporting stays enabled.

## WO-OMEGA-EXE-011 local rebuild

Double-click Build-Omega.cmd in the checkout. For unattended use run
the configured Python with `packaging/local_release.py --no-open`.
The private file `../omega-build.json` contains absolute paths named
`python`, `ui`, `native`, `review`, `pytest_path` (test packages),
`inno` (compiler folder), and `output`, plus the previously approved
`approval_sha256` of the review JSON. Keep it outside the repository.
Use the pinned isolated interpreter and a writable, private output directory.
Review changed resources separately before updating any approval.

Each invocation creates a new UTC/commit/random directory. Inspect release.json
and the step logs. A verified portable archive remains usable if installer
compilation subsequently fails. Extract the whole Omega folder before launch.
Normal launches share the current user's LocalAppData/Omega. For isolated tests
redirect LOCALAPPDATA, APPDATA and TEMP in the child to disposable folders.
The desktop runtime probes require the existing temporary authorization
marker and token. Use desktop-create once, desktop-check on restart and
desktop-play with a temporary synthetic sample.avi and matching sample.srt.

For rollback, close Omega and launch the earlier verified folder only if its
data schema is compatible. Keep independent state backups before changing
versions. Never replace a live folder or restore data automatically.

## Required inputs

- Original project-level `ui/main_v2.ui` (not tracked in any known Omega commit).
  Do not reconstruct it from a guessed layout. Supply the exact local file, plus
  any image resources it refers to. For cloud builds, review before adding to
  `Omega/ui/main_v2.ui`; the repository is public. Qt Designer QRC includes
  now require the exact original descriptors and explicitly listed images,
  with their relative project layout preserved (see WO-OMEGA-EXE-010).
- A reviewed **x64 libmpv runtime**: exactly one compatible libmpv DLL, its
  required DLL dependencies, and original license/notice material in a dedicated
  folder. A standalone `mpv.exe` is not sufficient.
- Optional x64 `ffmpeg.exe` (and required dependencies and notices) for thumbnails.
  Without FFmpeg, thumbnails can be unavailable under the existing behavior.
- Windows x64 and Python 3.12 for building. End users will not need installed
  Python or PySide6. `TMDB_READ_TOKEN` remains optional user configuration;
  never package a real credential.

The current build refuses absent, malformed or mismatched inputs before freezing.
Supply the original resources rather than a synthetic UI or private library.

## Local build from a repository checkout

From the Omega repo folder with Python 3.12 on Windows:

```text
python -m pip install -r packaging/requirements-windows.txt
python packaging/build_windows.py --ui "C:\path\to\ui\main_v2.ui" --runtime-dir "C:\path\to\reviewed-native" --prepare-review build/candidate-input-review.json
# Review the actual Designer UI, referenced images, each runtime binary and license.
# Inspect the private JSON review, then explicitly approve the exact input bytes:
python packaging/build_windows.py --ui "C:\path\to\ui\main_v2.ui" --runtime-dir "C:\path\to\reviewed-native" --approved-review build/candidate-input-review.json
```

The builder produces `dist/Omega-windows-x64-candidate.zip` only after Windows
frozen smoke verification. Unzip the **entire** Omega directory and double-click
`Omega.exe`. The internal directory must stay alongside it. One-folder
distribution is deliberate: Qt plugins and native playback dependencies can
be inspected and diagnosed. A per-user installer is optional (see below); the build is unsigned, and no one-file bundle is promised.

## Remote build (GitHub Actions)

The branch's source and packaging tests run separately from building. Once
the workflow is available for manual dispatch and the reviewed UI is present
in Git, use the `Omega Windows candidate` workflow with a reviewed HTTPS
runtime ZIP URL and exact SHA-256. The workflow creates a local input review bound to the owner-authorized checkout and pinned runtime, then requires that same manifest for packaging. The ZIP must be flat and contain only
the required DLLs, optional FFmpeg executable, original license/notice files.
Do not put credentials in the URL or private assets into a public repo or
artifact; the workflow requires explicit authorization before artifact creation.
The separate fixture-only probe downloads a pinned third-party runtime for tests; candidate builds require explicit owner-reviewed inputs. Public redistribution rights
and required source/notice obligations must be resolved before distribution.

## Runtime storage and checks

Frozen resources are read from PyInstaller's bundle; user library state,
profiles and caches use `%LOCALAPPDATA%\Omega\Media` and configuration uses
`%LOCALAPPDATA%\Omega\config`. Startup errors go to
`%LOCALAPPDATA%\Omega\logs\startup-<session-id>.log`. Source launches use their original
project root. No existing files are copied, migrated or deleted automatically;
a new executable starts with separate user state. Use the library's existing
source folder controls to point it at existing media.

The builder records exact input hashes and resolved package versions,
validates the executable architecture, and launches `Omega.exe --self-test
REPORT_JSON` in an isolated per-user directory. It checks frozen path isolation,
Qt loading of the original UI and required widgets, controller imports, and
native libmpv initialization and generated-media decoding with null audio/video output. It does **not**
instantiate the full controller. A second required executable invocation,
`--startup-test REPORT_JSON`, now checks actual controller construction and native
backend initialization, default profile button selection, settled empty Home,
and navigation to Player and back. Both modes redirect per-user paths to new
temporary storage before importing Omega paths, remove the optional TMDB token,
and run offscreen. The builder rejects a failed or missing startup report.
Neither mode scans the owner's library or qualifies GPU/audio playback, visuals,
shuffle, or existing-library migration. Manual Windows acceptance remains necessary.

## Independent regression issue

The original snapshot had a deterministic backup-recovery health-notes failure.
WO-OMEGA-EXE-002 corrected the double initial load and backup uniqueness.
The Windows source regression subsequently passed 23/23. Full regression is
reported separately from actual interactive qualification.

## Frozen pipeline probe — WO-OMEGA-EXE-002

The branch now runs a separate, temporary Windows packaging experiment.
It obtains the pinned x64 libmpv developer archive from the third-party
Windows builds listed by mpv's installation page and compares its exact
length and SHA-256 to upstream release metadata. It packages the active Omega
modules with a deliberately minimal synthetic Designer UI, tests the
frozen executable from an unrelated working directory with restricted PATH,
verifies the loaded native DLL location, then decodes generated silent PCM and
checks the playback clock. The fixture is marked and refuses normal startup
with exit 64. Only JSON evidence is uploaded; no executable or runtime is
distributed. Actual candidate packaging still requires the original UI and
owner-reviewed native runtime. It now requires both the source regression and
packaging-check jobs to pass.

The library recovery regression traced to the manager reloading an already
loaded repository, which erased the recovery notice. The fix preserves the
initial recovery state, makes rapid save backups unique and prevents backing
up a known corrupt primary over valid backups. This is a data-safety change,
not a library schema or UI migration. All tests use synthetic temporary state.

### Owner UI recovery / extended media smoke

The first genuine Windows probe and full regression completed successfully:
https://github.com/dantavomach1/Omega/actions/runs/49968668852 .
A follow-up expands the generated-media smoke to YUV4MPEG2 video frames.
This checks video dimensions and the playback clock but is not GPU/display
qualification or testing a real movie.

To prepare the missing original UI from a trusted local source tree, use
the recovery utility with its **exact** Designer file path:

```text
python packaging/collect_original_ui.py --ui "C:\path\to\ui\main_v2.ui" --output "C:\path\to\Omega-original-ui-review.zip"
```

The output ZIP is for owner review, not publication; it includes only the
original UI and supported explicit local image references with SHA-256
manifest. It rejects fixture XML, unresolved or unsupported QRC/absolute references and
private/runtime locations. It never recursively collects a project, reads
library state, or uploads files. Review even explicitly referenced images
and Designer properties for sensitive content before sharing.

### WO-OMEGA-EXE-003 — controller startup qualification

The synthetic Designer fixture has only the additional Home scroll and Player
video host widgets needed to exercise existing controller code. No original UI
is reconstructed or replaced. The probe must remain non-distributable and the
candidate must pass the same two checks with the genuine UI. Startup test
records each completed checkpoint, timeout or callback error; the outer build
process limits execution to 120 seconds. The new test and its Windows CI result
are separate from the earlier native decode tests.


### WO-OMEGA-EXE-004 — per-user installer and reversible release directories

The optional installer uses Inno Setup 6's locally installed ISCC compiler
(no automatic third-party installer download). After both frozen checks,
the builder writes a release manifest covering every payload file, including
the build evidence, and derives a content-based candidate ID. This is a
checksum, not an Authenticode signature or a semantic production version.

```text
python packaging/build_windows.py --ui "C:\path\to\ui\main_v2.ui" --runtime-dir "C:\path\to\reviewed-native" --approved-review build/candidate-input-review.json --installer-output dist/OmegaSetup.exe
```

The candidate setup requires no administrator access. Each build gets a
distinct per-user installation and uninstall identity under
`%LOCALAPPDATA%\Programs\Omega\releases\candidate-<id>` and a matching
Start Menu shortcut. Setup refuses an alternate destination or an existing
release directory, rather than overwriting it. There is no automatic launch,
update, forced app shutdown, data migration, or recursive uninstall deletion.

To revert binaries, close Omega completely and start the previous candidate
from its own shortcut; optionally uninstall the newer release via Windows
Installed Apps. Never run two releases against the same data simultaneously.
This preserves binaries, not schema compatibility: before a future
schema-changing release a separate data backup/restore and migration plan
must be verified. User state in `%LOCALAPPDATA%\Omega` is not installer-managed.

The cloud fixture compiles two setup executables from the tested frozen probe
with distinguishable synthetic payload IDs. It installs them under a temporary
test root, verifies installed file hashes and real frozen startup, refuses a
same-release reinstall, removes the new release and re-launches the old one,
then removes both and compares an independent synthetic user-data sentinel.
The two payloads use the same app code, not two independently developed Omega
versions. Only JSON evidence leaves the runner. The genuine UI/runtime
candidate remains blocked; actual owner-machine installer UX, Windows
SmartScreen, privileges, and existing-library rollback require acceptance.


### WO-OMEGA-EXE-005 — crash evidence and session ownership

Lock-aware frozen releases acquire an OS-enforced file lock under
`%LOCALAPPDATA%\Omega\runtime\instance.lock` before opening any application
data or writing a session journal. A competing release exits with code 75
and a clear notice; the existing session keeps running. The lock file must
not be deleted; the OS releases its lock on process termination. Old
pre-lock executables and source launches are not coordinated by this gate.

The atomic `runtime/session.json` journal records the session ID, PID,
last observed exit state and unique log filename. A prior active, failed,
callback-error or unreadable journal causes a recovery notice and then
normal startup; no automatic deletion or reset of user data. Each session's
log is retained separately; native faulthandler output is best-effort.
Logs may contain private paths and are never uploaded automatically.
Logs can grow over time. This is not a repair of every failure or a
guarantee of durability on abrupt physical power loss.

ProfileStore now writes JSON via same-directory flush and replace, preserves
the previous structurally valid profile file as `profiles.json.last-good`,
and recovers it if the primary is unreadable. Before replacing an invalid
primary, it preserves those bytes in a uniquely named local corrupt-state
copy. A write failure logs a warning rather than truncating the profile.
This preserves one prior snapshot, not necessarily the latest unsaved edits.
The library repository's existing atomic saves and backup behavior are unchanged.

A required frozen `--runtime-test REPORT_JSON` uses only disposable
synthetic data. It runs competing OS processes, forcibly terminates the
holder, proves restart and previous-log retention, evaluates failure and
callback classification, and verifies profile recovery. The installer probe
also exercises the same shared lock with two separately installed fixture
release executable paths. These are not real owner-data, physical power-loss
or real GPU crash tests. Full offline user-data backup/restore and cross-schema
rollback still require a separate qualification pass.


### WO-OMEGA-EXE-006 — local data maintenance

The candidate installer adds a release-specific **Data Maintenance** Start
Menu shortcut (or run `Omega.exe --maintenance`). This separate native
window can create a private backup ZIP, verify one, restore managed state
with explicit confirmation, or recover an interrupted restore. Close Omega
and any source/pre-lock releases beforehand; cooperating frozen releases
share the same OS lock for maintenance and normal startup.

The version-1 snapshot covers explicitly enumerated library JSON and
legacy source lists, profiles and last-good profile, home and segment-skip
state, shuffle/feedback/history, known metadata JSON, and bounded existing
library recovery JSON matching the repository's backup filename convention.
Files are copied byte-for-byte, not parsed/reformatted during backup.
It excludes movies, shows, artwork/image/video files, thumbnails, arbitrary
cache files, profile quarantine copies, logs, runtime locks, executable
files, environment tokens and secret directories. Referenced file paths
remain unchanged; source availability and custom assets must be reviewed
separately. This is a **managed-state backup**, not a complete disk backup.

Each archive contains a versioned manifest listing SHA-256 and byte length
of every entry. Verification rejects mismatched or extra entries, path
traversal, duplicate/case-colliding names, unsupported members and over-limit
data. Limits are 128 managed files, 128 MiB per file, 512 MiB total payload.
Limits fail explicitly rather than truncating. Hashes establish integrity,
not source authenticity; archives are NOT encrypted and may contain sensitive
library titles, paths, profile names and settings. Store them privately on
a separate drive, and never upload them automatically.

Restore requires a valid supported snapshot, structurally readable JSON
and an explicit user confirmation. Existing managed files missing from
the archive are removed from live state only after an exact verified
pre-restore ZIP is saved in `%LOCALAPPDATA%\Omega\backups`. Unmanaged files
are not touched. A durable restore journal fences normal app startup
before any state mutation. Regular restore failures attempt exact rollback;
forced termination leaves the journal and requires the Maintenance window's
Recover interrupted restore button. Recovery verifies the recorded rollback
archive and restores its exact bytes before clearing the journal. Do not
delete the journal to bypass recovery. Rollback archives remain local.
This does not certify compatibility with future data schemas or physical
power-loss durability. Old executables that lack the restore fence must
remain closed.

The frozen `--backup-test REPORT_JSON` exercises backup, restore and a real
child process forcibly terminated after writing a changed library file;
normal startup must refuse the incomplete transaction, and recovery must
restore the exact original managed bytes. The test also opens the actual
native maintenance window offscreen and checks the recovery-button state.
All fixtures are temporary and no private data is used. Candidate publication
requires the backup report in addition to the runtime/startup checks.

### WO-OMEGA-EXE-007 — original-project import

In **Omega Data Maintenance**, choose **Import existing Omega project…**.
Select the old project's data root (for example the `media-tv-brain` folder
containing `Media`, not the Python package beneath it). Close the old source
application and all frozen Omega releases before proceeding. Preview is read-only;
it identifies the managed files to import, destination files that will be
replaced or removed, and explicitly added source paths. Confirmation defaults
to No. The importer does not move, copy, scan or delete your actual media.

The existing library is copied as managed state; when necessary, the old
implicit `Media/Shows` and `Media/Movies` directories become explicit paths
in the copied library. Legacy source-list paths are merged without reenabling
disabled records. Config-only source lists are accepted when no library exists.
Existing library source records take precedence over the legacy config mirror.
Absolute paths are retained; relative or malformed source paths fail closed.
The normal startup legacy source-list merge now preserves structured records
and avoids adding duplicate paths. This prevents the first frozen launch
from discarding imported source settings.

Source and destination must be separate, non-overlapping directories. The
import checks both inventories again under the destination lock, rejects
changes since preview, and retains verified separate original and import
snapshots in the destination's private backups folder. The shared restore
transaction then preserves exact previous destination state in its verified
rollback ZIP and applies the import. Interrupted imports use the same
Restore Recovery button and startup fence as ordinary restoration. All three
archives may contain private data; none is uploaded. This is not a merge of
two user libraries; it replaces managed destination state after confirmation.

Non-cooperating source releases cannot be locked without modifying the old
tree, so closing the old application is essential. Embedded title/art paths,
external drive availability, playback, unusual source layouts, very large
libraries and actual owner-data compatibility remain unqualified. Preview
and import are synchronous, bounded by the managed-state snapshot limits.
The frozen backup qualification now also exercises the importer, legacy
merge, actual LibraryManager/scanner discovery of original media roots,
disabled-source retention, original-tree preservation and exact rollback,
using temporary synthetic data only.


### WO-OMEGA-EXE-008 — approved candidate input snapshot

**Prefer a private local Windows build for the original Omega.** The reviewed
Designer file and native runtime do not have to be committed or uploaded.
Use the exact original `ui/main_v2.ui` path and a dedicated flat directory
containing only the reviewed x64 libmpv DLL and dependencies, optional FFmpeg,
and their original license/notice files. Do not point the runtime directory
at the old project root or a general Downloads folder.

The candidate CLI now requires an explicit two-step input gate:
1. `--prepare-review build/candidate-input-review.json` inventories the exact
   resource and native filenames, byte lengths and SHA-256 checksums without
   producing an executable. Existing review files are never overwritten.
   The JSON contains logical bundle-relative names, not absolute local paths.
   It is not proof of copyright clearance, security or authenticity: inspect
   the actual UI, assets, DLL origins and licenses before approving.
2. `--approved-review build/candidate-input-review.json` approves those exact
   input bytes for a build. Changed, extra, malformed or missing inputs fail
   before freezing. Create a new review if the inputs change. The builder
   copies only approved inputs into a disposable staging tree, revalidates
   their file membership and hashes, and uses the staged copies. It verifies
   the resulting resource, native binary and notice bytes; the manifest and
   installer seal bind the payload to the approved review.

All candidate UI validation paths now reject explicit image references in
known private/runtime directories, links/junctions in selected paths and
case-colliding bundle destinations. The ordinary candidate builder no longer
relies on the separate UI collector to impose these restrictions. Native
review rejects unrelated files/subdirectories, rather than collecting or
silently ignoring them. A deliberately named asset can still contain sensitive
content; neither path checks nor checksums can inspect the meaning of an image,
text, or binary. Owner review remains essential. This is an integrity gate,
not code signing, malware analysis, license verification or protection against
a hostile local process. The approved review is included in candidate build
evidence; do not share it publicly without reviewing its filenames.

The GitHub manual-dispatch workflow prepares its review only after the explicit
public-distribution authorization and checksum-pinned runtime fetch. It does
not automatically publish the owner's local UI. The fixture path remains
separate, marked non-distributable, and produces JSON evidence only.

The actual original UI and reviewed native runtime remain missing from the
repository; the genuine candidate path has not been executed with those inputs.


### WO-OMEGA-EXE-010 — original Qt resource registration

Owner WO-OMEGA-EXE-009 located the original 56,215-byte Designer UI and
191-byte `resources.qrc`, four explicitly identified JPEGs, and a local
x64 libmpv DLL. The owner-local Git and archive requests failed with
SEC_E_NO_CREDENTIALS. Neither the candidate nor installer was built.
The local DLL origin remains undocumented; original notice files alone do
not establish provenance or redistribution clearance.

The builder now recognizes Designer `<resources><include location="..."/></resources>`
and standard `:/...` / `qrc:/...` image references. It inventories the exact
QRC XML, declared image bytes, prefixes and aliases as part of the approved
input review. Only standard, UTF-8, image-only QRC descriptors are supported.
Missing files or virtual paths, absolute paths, escaping/private paths,
links/junctions, duplicate virtual names, localized/custom groups, arbitrary
file types and custom DTDs fail closed. Owner review of the image content
and runtime provenance remains required.

After copying the exact approved inputs to temporary staging, the builder
invokes the pinned PySide6 installation's own `rcc.exe -binary -no-compress`
to compile the original descriptors, without updating the original Designer
file or QRC. It includes both the original inputs and generated binary
resources in the verified payload. Frozen startup registers the binary
resources with `QResource.registerResource` before `QUiLoader.load`,
and hashes bytes read from every registered virtual image via `QFile`.
The generated resource archive and manifest hashes and observed resource
count are required by the installer seal. The source-mode UI loader remains
unchanged in behavior. Qt documentation: https://doc.qt.io/qt-6/resources.html
and https://doc.qt.io/qt-6/qresource.html.

The Windows packaging probe now uses a genuine synthetic QRC descriptor with
a generated 8x8 BMP and a Designer icon reference. The frozen test must
register it, match its exact bytes and obtain a non-null icon pixmap from
the loaded UI. This is not visual acceptance of the owner's original UI.

If Git retrieval is blocked, extract a verified source-only archive of the
exact commit into a new, isolated directory. This is a source snapshot, not a
Git worktree or repo history. Keep the owner's original files outside the
archive and point `--ui` and `--runtime-dir` at their exact local locations.
Regenerate the approved review using the new code; do not approve the
preliminary review or bypass resource checks. Use an independently reviewed
native runtime with documented origin and original notices, not an unverified
binary silently substituted into the package. No owner files or runtime
binaries are needed in the public repository.
