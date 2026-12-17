# Omega Known Limitations (Lightweight)

## 1. Current Known Limitations
- Home can still get stuck, or appear stuck, at "Preparing Home" until a focused diagnostic pass proves otherwise.
- GUI runtime verification may require the user's exact Windows + PySide6 + MPV environment.
- Local media/source paths are private and not committed, so automated tests may need fake-library fixtures.
- Some behavior cannot be fully verified from GitHub snapshot/state alone.
- `player/controller.py` is large/high-risk and should be edited carefully.

## 2. Verification Gaps
- Need reliable startup checks.
- Need focused Home readiness checks.
- Need source/library health checks.
- Need clear terminal/log output for user to send back.

## 3. Recently Resolved / Controlled
- `AGENTS.md` now defines Codex interaction rules.
- Accidental governance scope drift was cleaned up so only `AGENTS.md` remained from that pass.
- Home tuning contract mismatch that caused `HomeLayoutTuning` startup attribute crashes is now controlled by code alignment and a regression test.

## 4. Update Rules
- Add a limitation when a pass discovers something incomplete or unverified.
- Remove or move a limitation only when a later pass verifies it.

## 5. Windows executable candidate
- Original project-level ui/main_v2.ui and native libmpv runtime are absent from the repository. An isolated Windows frozen fixture has verified Qt loading and synthetic audio/video decode; genuine UI startup, full Home and playback remain unverified.
- WO-OMEGA-EXE-002 narrowly fixes the previously failing backup-recovery health notes and rapid-save backup integrity; Windows source regression passed 23/23. Full interactive Home/player qualification still requires the original Designer UI and actual owner runtime.

- WO-OMEGA-EXE-003 adds isolated controller startup/empty Home/Player navigation checks to the packaging gate. Synthetic fixture results are not evidence of genuine UI fidelity, GPU playback, or owner-library behavior.

- WO-OMEGA-EXE-004 adds side-by-side releases and payload seals. Binary rollback does not reverse data-schema migrations. Real candidate installation, signing/SmartScreen and owner-library data migration remain unqualified; do not run multiple releases against one library.

- WO-OMEGA-EXE-005 adds lock-aware frozen session ownership, separate crash logs and last-good profile recovery. Pre-lock releases/source launches, physical power loss, complete user-data backup/restore and cross-schema migration remain outside this qualification.

- WO-OMEGA-EXE-006 implements allowlisted managed-state backup/restore and interrupted-restore fencing. Archives are private, unencrypted and not signed; media, external custom art, arbitrary caches and quarantine files are excluded. Future schema compatibility, source-tree migration, real owner-data verification and physical power-loss recovery remain unqualified.

- WO-OMEGA-EXE-007 adds preview/confirmation-gated old-project migration using the existing restore transaction. It preserves absolute source paths and old implicit Shows/Movies roots; source application must be closed, media/art files are not migrated, embedded paths and actual external drive availability are not validated, and real owner-data migration/playback remains unqualified.

- WO-OMEGA-EXE-008 adds an explicit SHA-256 candidate input review, staged snapshot, shared private-resource path exclusions, and installer payload verification. Hashes are integrity evidence, not provenance, signature, license clearance or malware scanning. Genuine owner UI/runtime and interactive Windows acceptance remain blocked.

- WO-OMEGA-EXE-010 supports standard original QRC image descriptors, exact input review, compiled binary resource registration before frozen UI loading, byte-level verification and synthetic icon rendering qualification. Owner UI/resource file content is not present here; unusual QRC layouts, localized/custom resource groups, real owner assets, runtime provenance and true interactive display remain to be reviewed/tested.
