"""Explicit frozen acceptance on a token-guarded temporary profile only."""
import json
import time


def exercise(directory, mode):
    from omega.paths import APP_ROOT, ensure_mpv_dll_on_path
    if APP_ROOT != directory / "Omega":
        raise RuntimeError("Test root mismatch")
    ensure_mpv_dll_on_path()
    from PySide6.QtWidgets import QApplication
    from PySide6.QtCore import Qt, QTimer
    from PySide6.QtTest import QTest
    from omega.theme import apply_dark_palette
    from omega.ui_loader import load_main_window
    from omega.player.controller import PlayerController

    app = QApplication([])
    apply_dark_palette(app)
    win = load_main_window()
    c = PlayerController(win)
    win.show()
    win.activateWindow()
    report = {}

    def save(name, value):
        report[name] = value
        (directory / (mode + ".json")).write_text(json.dumps(report, indent=2), encoding="utf8")

    def wait(condition):
        end = time.monotonic() + 25
        while not condition():
            if time.monotonic() > end:
                raise RuntimeError("Timed out after " + str(list(report)))
            QTest.qWait(40)

    gate = c._viewer_profile_gate
    wait(gate.isVisible)
    store = c._viewer_profile_store
    if mode == "desktop-create":
        if len(store.profiles()) != 1:
            raise RuntimeError("Expected a fresh default viewer")
        gate._card_buttons[-1].click()
        wait(lambda: len(store.profiles()) == 2)
    gate._card_buttons[1].click()
    wait(lambda: not c._viewer_startup_gate_active and c.homeContent.isVisible())
    save("profile", store.active_profile_id())
    c._top_nav_buttons["settings"].click()
    hub = c._settings_hub
    wait(hub.isVisible)
    hub.open_section("themes")
    browser = hub.browser
    if mode == "desktop-create":
        for preset in ("Ivory Afterglow", "Midnight OLED"):
            browser.select(preset)
            if browser.selected != preset or c._personalization["preset"] == preset:
                raise RuntimeError("Preview changed the active theme")
            browser.apply.click()
            QTest.qWait(180)
            save(preset, c._personalization["preset"])
            win.grab().save(str(directory / (preset + ".png")))
        browser.undo.click()
        hub.open_section("settings")
        hub.preferences["show_saved_mixes"].click()
    save("theme", c._personalization["preset"])
    save("mixes", c._viewer_profile_current_preferences()["show_saved_mixes"])
    if report["theme"] != "Ivory Afterglow" or report["mixes"]:
        raise RuntimeError("Unexpected persisted choices")
    win.showMaximized()
    QTest.qWait(300)
    win.showNormal()
    win.resize(760, 600)
    QTest.qWait(400)
    save("settings", [win.width(), win.height(), hub.picker.isVisible()])
    c._top_nav_buttons["player"].click()
    QTest.qWait(400)
    c.playerPrevBtn.setFocus()
    QTest.keyClick(c.playerPrevBtn, Qt.Key_Tab)
    save("tab", win.focusWidget() == c.playerBackBtn)
    QTest.keyClick(c.playerBackBtn, Qt.Key_Backtab, Qt.ShiftModifier)
    save("backtab", win.focusWidget() == c.playerPrevBtn)
    win.grab().save(str(directory / (mode + ".png")))
    if mode == "desktop-play":
        sample = directory / "sample.avi"
        if not sample.is_file() or sample.resolve().parent != directory:
            raise RuntimeError("Missing local test video")
        m = c._mpv.player
        c.playerVolumeSlider.setValue(15)
        c.play_path(str(sample))
        wait(lambda: (m.time_pos or 0) > .2)
        save("playing", [m.time_pos, m.current_vo, m.current_ao, m.width, m.height])
        save("tracks", [t["type"] for t in m.track_list])
        save("volume", m.volume)
        QTest.keyClick(c.playerPlayPauseBtn, Qt.Key_Space)
        QTest.qWait(150)
        save("pause", m.pause)
        c.playerSeekSlider.jumpRequested.emit(500)
        QTest.qWait(350)
        save("seek", m.time_pos)
        QTest.keyClick(c.playerPlayPauseBtn, Qt.Key_Return)
        QTest.qWait(300)
        save("resume", [m.pause, m.time_pos])
        c.playerFullscreenBtn.click()
        QTest.qWait(700)
        fs = c._fs_window
        save("fullscreen", [fs.isFullScreen(), m.time_pos, m.current_vo])
        save("capture", fs.screen().grabWindow(int(fs.winId())).save(
            str(directory / "fullscreen.png")) if fs.isActiveWindow() else False)
        if (directory / "observe").exists():
            m.command("seek", 0, "absolute")
            QTest.qWait(4700)
        QTest.keyClick(fs, Qt.Key_Escape)
        QTest.qWait(350)
        save("exit_fullscreen", c._fs_window is None)
        c.playerStopBtn.click()
        wait(lambda: m.idle_active)
    if mode == "desktop-stress":
        _stress(c, directory, wait, save)
    QTimer.singleShot(150, win.close)
    result = app.exec()
    save("backend_released", c._mpv is None)
    return result


def _stress(c, directory, wait, save):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    from omega.ui.thumbnails import EpisodeThumbnailer

    def require(ok, message):
        if not ok:
            raise RuntimeError(message)

    sample = directory / "sample.mkv"
    require(sample.is_file() and sample.resolve().parent == directory, "Missing temporary clip")
    worker = EpisodeThumbnailer(directory / "cache", 2)
    thumb = worker.ensure_thumbnail(directory, sample)
    save("thumbnail_cached", thumb is not None)
    if thumb is None:
        require(worker.is_available(), "FFmpeg unavailable")
        wait(lambda: not worker.done_queue().empty())
        _, thumb, ok = worker.done_queue().get_nowait()
        require(ok, "Thumbnail failed")
    require(thumb.stat().st_size > 0, "Empty thumbnail")
    save("thumbnail", [worker.ffmpeg, thumb.stat().st_size])
    m = c._mpv.player
    c.playerVolumeSlider.setValue(12)
    c.play_path(str(sample))
    wait(lambda: (m.time_pos or 0) > .25 and m.current_ao and m.current_vo)
    save("outputs", [m.current_vo, m.current_ao, m.duration])
    host = int(c.videoHost.winId())
    c._player_refresh_track_state()
    audio = c.playerAudioBox
    subs = c.playerSubtitlesBox
    wait(lambda: audio.count() == 2 and subs.count() >= 2)
    for index in (1, 0):
        audio.setCurrentIndex(index)
        wait(lambda: str(m.aid) == str(index + 1))
        save("audio_" + str(index), [m.aid, audio.currentText()])
    for index in (1, 0, 1):
        subs.setCurrentIndex(index)
        wait(lambda: bool(m.sub_visibility) == bool(index))
        save("sub_" + str(index), [m.sid, m.sub_visibility])
    c.playerMuteBtn.click()
    wait(lambda: m.mute)
    c.playerMuteBtn.click()
    c.playerVolumeSlider.setValue(9)
    wait(lambda: not m.mute and m.volume == 9)
    save("volume_after_unmute", m.volume)
    c.playerPlayPauseBtn.click()
    wait(lambda: m.pause)
    c.playerSeekSlider.jumpRequested.emit(500)
    wait(lambda: abs((m.time_pos or 0) - 45) < 1)
    save("paused_at", m.time_pos)
    c.playerPlayPauseBtn.click()
    wait(lambda: not m.pause and m.time_pos > 45.2)
    for i in range(12):
        delay = 350 if i < 4 else 45
        c.playerFullscreenBtn.click()
        QTest.qWait(delay)
        fs = c._fs_window
        require(fs and fs.isFullScreen() and fs.isAncestorOf(c.videoHost), "Fullscreen host missing")
        if i == 0:
            fs._show_controls()
            require(fs.audio.count() == 2 and fs.subs.count() >= 2, "Missing fullscreen choices")
            fs.audio.setCurrentIndex(1)
            wait(lambda: str(m.aid) == "2")
            fs.subs.setCurrentIndex(0)
            wait(lambda: not m.sub_visibility)
            fs.subs.setCurrentIndex(1)
            wait(lambda: m.sub_visibility)
            save("fullscreen_tracks", [fs.audio.currentText(), fs.subs.currentText()])
            fs.controls.grab().save(str(directory / "fullscreen-controls.png"))
            fs.playPauseBtn.click()
            wait(lambda: m.pause)
            fs.playPauseBtn.click()
            wait(lambda: not m.pause)
        QTest.keyClick(fs, Qt.Key_Escape)
        QTest.qWait(delay)
        require(c._fs_window is None and c.videoHost.isVisible() and
                c.videoHost.parentWidget() is c.videoFrame and int(c.videoHost.winId()) == host and
                int(m.wid) == host and m.current_vo and m.current_ao, "Video host changed")
        save("cycles", [i + 1, m.time_pos])
    require(m.time_pos > 45.5, "Clock stalled")
    c.playerStopBtn.click()
    wait(lambda: m.idle_active)
    for page in ("settings", "home", "player"):
        c._top_nav_buttons[page].click()
        QTest.qWait(180)
    c.play_path(str(sample))
    wait(lambda: (m.time_pos or 0) > .2)
    c._mpv.seek_seconds(88)
    wait(lambda: (m.time_pos or 0) > 87)
    wait(lambda: m.idle_active)
    c._top_nav_buttons["home"].click()
    wait(c.homeContent.isVisible)
    save("completed_home", True)
