# Settings and themes

This candidate is based on the Windows foundation at `f3f1bc9`. Existing installations and profiles do not require migration. The new panel is built in Python. It uses the original search page and the same profile store. The three library tabs stay available through Library. Existing theme, fonts, layout and animation shortcuts open their corresponding settings sections.

## Behavior

- Below 800 logical pixels of available panel width, a section picker replaces the sidebar. The content area is capped on large screens. Short windows scroll vertically.
- The gallery renders two rows at a time. Use Search and the style list to narrow the catalog. Clicking a card previews its colors using a landscape and a sample control. The illustration is a color sample, not installed wallpaper.
- Apply changes the preset, colors and glass. Undo reverts the last theme within that profile for this session. Switching profiles or manually changing glass or the accent clears the undo snapshot. Media selections, page backgrounds, typography, startup and saved layout are independent.
- General, playback and background controls take effect immediately. Typography and startup use explicit save buttons. Startup preview shows the existing fade timing. Layout retains the earlier settings grid as a reference. The new settings panel arranges itself automatically.
- The controller owns storage and live application of the theme. Explicit edits bypass the playback state save throttle. The UI tests skip if Qt is unavailable. A skipped UI suite is not visual verification.

## Windows acceptance

Use a clean, separate checkout in a folder named `omega` under a fresh test root. Keep the current installation closed and leave existing profiles untouched. Read AGENTS.md. Use the project's Python 3.12 environment and PySide6 6.8.3. Run the following from the checkout.

```text
python -m compileall -q .
python -m pytest -q
```

For interactive verification use the original reviewed UI and resources in the test root at their original relative paths, with the approved local x64 libmpv runtime. Do not add those inputs to Git. Launch `python -m omega.main` from the parent of the checkout. Use a disposable profile and no real media folders.

1. Select a profile. Open Settings from navigation. Visit all nine sections. Check 100% and 150% scaling, compact, 1080p and maximized windows. Look for hidden actions, overlapping text and sideways scrolling.
2. Search an unmatched phrase, clear it, filter by style, and browse the last page. Use keyboard focus and Space to preview. Apply light and dark themes and undo once. Verify the sidebar and controls remain legible.
3. Save a custom font and startup speed. Set test artwork. Apply another theme, switch profiles and restart. Verify independence of profiles and retention of artwork, typography, Home choices and startup speed.
4. Check subtitle settings and marker switches. Navigate from Settings to Library, Media Library and Sources, then back. Confirm the existing Home and Player pages remain usable.
5. Report the exact commit, test count and skips, dimensions, visual defects and whether a restart preserved state. Keep screenshots private.

To roll back, close this test instance and return to the previous checkout. Do not copy the test root or its profile files into the existing installation.

## Profile isolation and navigation follow-up

Run `python -m pytest -q tests/test_settings_profiles.py` from the checkout. With Qt installed the test starts two processes using temporary state and the repository's test window, with the real controller and no media backend. The test adds the outer navigation host to exercise the buttons that were absent in earlier runs.

For the original Windows interface repeat the following on a fresh disposable checkout. Leave existing profiles intact. Older test profiles may already contain a saved copy of another viewer's theme, which cannot reliably be distinguished from an intentional selection.

1. Give viewer A the light Ivory Afterglow theme and a test background. Use Add Profile, then open viewer B. Verify Aurora, default layout tuning, no copied avatar or background, and no Undo from A.
2. Set B to Midnight OLED. Restart and check B, then A, then B again. Confirm their individual colors and artwork persist.
3. Check the visible outer navigation highlight on Home, Player and Settings, including after changing themes. Check the compact picker at 100% and 150% scaling.
4. Request a 760-pixel window. Record the actual logical width and the window's minimumWidth and minimumSizeHint. If it clamps, identify which widget or layout imposes the minimum. Do not force a smaller minimum over the original UI.
5. Close normally and separately repeat rapid teardown. Record any Python traceback or Qt warning with its triggering sequence. Keep local paths and screenshots private.
