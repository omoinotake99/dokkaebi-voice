"""도깨비 목소리 — 프로그램 시작점 (설정 창 + 알림 영역 아이콘).

  DokkaebiVoice.exe           창을 띄우고 실행
  DokkaebiVoice.exe --tray    창 없이 알림 영역에서만 실행 (Windows 시작 시 자동 실행용)
  DokkaebiVoice.exe --selftest
창을 닫아도 알림 영역(시계 옆)에 남아 폰에서 보낸 소리를 계속 받습니다.
"""
import ctypes
import datetime
import faulthandler
import os
import ssl
import sys
import threading
import traceback
import urllib.request
import winreg

import clone
import core
import fx
import recorder
import telegram_bot

kernel32 = ctypes.windll.kernel32
user32 = ctypes.windll.user32
ERROR_LOG = os.path.join(core.APP_DIR, "error.log")
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
RUN_NAME = "DokkaebiVoice"
_errlog = None


# ───────────────────────── 오류 기록 ─────────────────────────
def setup_error_log():
    global _errlog
    try:
        if os.path.exists(ERROR_LOG) and os.path.getsize(ERROR_LOG) > 1_000_000:
            os.replace(ERROR_LOG, ERROR_LOG + ".old")
        _errlog = open(ERROR_LOG, "a", encoding="utf-8", buffering=1)
        _errlog.write(f"=== {datetime.datetime.now():%Y-%m-%d %H:%M:%S} 시작 {core.VERSION} ===\n")
        faulthandler.enable(_errlog, all_threads=True)
    except OSError:
        return
    if sys.stdout is None:  # 창 없는 exe
        sys.stdout = sys.stderr = _errlog

    def log(where, t, v, tb):
        try:
            _errlog.write(f"[{datetime.datetime.now():%H:%M:%S}] {where}\n" + "".join(traceback.format_exception(t, v, tb)))
        except Exception:
            pass

    sys.excepthook = lambda t, v, tb: log("main", t, v, tb)
    threading.excepthook = lambda a: log(f"thread {a.thread.name if a.thread else '?'}", a.exc_type, a.exc_value, a.exc_traceback)


# ───────────────────────── 자동 실행 ─────────────────────────
def launch_command():
    if getattr(sys, "frozen", False):
        return f'"{sys.executable}" --tray'
    pyw = os.path.join(os.path.dirname(sys.executable), "pythonw.exe")
    return f'"{pyw}" "{os.path.abspath(__file__)}" --tray'


def set_autostart(on):
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as k:
        if on:
            winreg.SetValueEx(k, RUN_NAME, 0, winreg.REG_SZ, launch_command())
        else:
            try:
                winreg.DeleteValue(k, RUN_NAME)
            except FileNotFoundError:
                pass


def autostart_on():
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as k:
            winreg.QueryValueEx(k, RUN_NAME)
            return True
    except OSError:
        return False


# ───────────────────────── 설정 창이 부르는 함수 ─────────────────────────
def _result(fn, fail, **extra):
    """fn() 을 실행해 설정 창용 결과로: 안내 문구(Refused)는 그대로, 예상 못 한 오류는 fail 문구로."""
    try:
        return {"ok": True, **extra, **(fn() or {})}
    except core.Refused as e:
        return {"ok": False, "message": str(e)}
    except Exception as e:
        return {"ok": False, "message": f"{fail}: {e}"[:200]}


class Api:
    """ui/app.html 이 window.pywebview.api.* 로 부름.
    (pywebview 가 공개 속성을 훑으므로 속성 이름은 모두 '_' 로 시작)"""

    def __init__(self, server):
        self._server = server
        self._tg = telegram_bot.TelegramBot(server)
        self._window = None
        self._qrs = {}

    def _qr_for(self, url):
        if not url:
            return ""
        if url not in self._qrs:
            if len(self._qrs) > 8:
                self._qrs.clear()
            self._qrs[url] = core.qr_svg(url)
        return self._qrs[url]

    def init(self):
        s = core.settings
        presets = []
        for pid, b in core.BASE_PRESETS.items():
            p = core.preset_params(pid)
            presets.append({"id": pid, "name": b["name"], "desc": b["desc"],
                            **{k: p[k] for k in core.TUNABLE},
                            "default": {k: b[k] for k in core.TUNABLE}})
        return {
            "version": core.VERSION, "presets": presets, "voices": core.VOICES + clone.voice_options(),
            "clones": clone.voices(),
            "sfx": [{"id": k, "name": v[0]} for k, v in fx.SFX.items()],
            "devices": core.output_devices(), "phrases": s["phrases"],
            "settings": {k: s[k] for k in ("port", "default_preset", "max_volume", "output_device",
                                           "lead_silence", "close_to_tray", "paused", "emotion")},
            "autostart": autostart_on(),
        }

    def state(self):
        if _hidden:  # 창이 숨겨져 있으면 주소·인증서 확인 등을 하지 않음
            return {"hidden": True}
        url = core.phone_url()
        self._server.refresh_cert(core.lan_ips())
        return {
            "running": self._server.running(), "error": self._server.error, "paused": core.settings["paused"],
            "url": url, "local_url": f"https://localhost:{core.settings['port']}/?k={core.settings['token']}",
            "qr": self._qr_for(url), "playing": core.player.playing,
            "history": list(core.history)[:40],
            "clients": [{"ip": ip, **c} for ip, c in sorted(core.clients.items(), key=lambda x: x[1]["last"], reverse=True)],
        }

    def _do(self, coro):
        return _result(lambda: {"seconds": self._server.run(coro)}, "문제가 생겼어요")

    def say(self, text, preset, volume):
        return self._do(core.say(text, preset, volume, force=True))

    def sfx(self, sid, volume):
        return self._do(core.play_sfx(sid, volume, force=True))

    def stop(self):
        core.player.stop()

    def save_preset(self, pid, data):
        if pid not in core.BASE_PRESETS:
            return
        b = core.BASE_PRESETS[pid]
        v = data.get("voice")
        num = lambda k, lo, hi, t=float: max(lo, min(hi, t(data.get(k, b[k]))))
        core.settings.setdefault("presets", {})[pid] = {
            "voice": v if v in dict(core.VOICES + clone.voice_options()) else b["voice"],
            "speed": num("speed", -50, 50, int),
            "pitch": num("pitch", -12, 12, int),
            "formant": num("formant", 0.65, 1.4),
            "intonation": num("intonation", 0.0, 2.0),
            "pause": num("pause", 0.0, 2.0),
            "space": num("space", 0.0, 2.0),
        }
        core.save_settings()

    def reset_preset(self, pid):
        core.settings.get("presets", {}).pop(pid, None)
        core.save_settings()

    def set_phrases(self, lst):
        core.set_phrases(lst)
        return core.settings["phrases"]

    def save_settings(self, data):
        s = core.settings
        if data.get("default_preset") in core.BASE_PRESETS:
            s["default_preset"] = data["default_preset"]
        s["max_volume"] = max(5, min(100, int(data.get("max_volume", s["max_volume"]))))
        dev = data.get("output_device", "")
        # 지금 꺼져 있는 블루투스 스피커라도 이미 고른 것이면 그대로 둠 (켜지면 그쪽으로 재생)
        s["output_device"] = dev if dev in core.output_devices() or dev == s["output_device"] else ""
        s["lead_silence"] = max(0.0, min(2.0, float(data.get("lead_silence", s["lead_silence"]))))
        s["close_to_tray"] = bool(data.get("close_to_tray", True))
        s["emotion"] = max(0.0, min(2.0, float(data.get("emotion", s.get("emotion", 1.0)))))
        core.save_settings()
        return {"ok": True}

    def speakers(self):
        """스피커 목록 새로 고침 (블루투스 연결 뒤)."""
        return {"devices": core.output_devices(refresh=True), "current": core.settings["output_device"]}

    def test_speaker(self):
        """고른 스피커로 짧은 시험 소리."""
        return _result(lambda: core.test_speaker(), "시험 소리를 내지 못했습니다")

    def set_paused(self, on):
        core.settings["paused"] = bool(on)
        core.save_settings()
        refresh_tray()

    def set_autostart(self, on):
        try:
            set_autostart(bool(on))
            return {"ok": True}
        except OSError as e:
            return {"ok": False, "message": str(e)}

    def set_port(self, port):
        try:
            port = int(port)
        except (TypeError, ValueError):
            return {"ok": False, "message": "숫자를 넣어 주세요."}
        if not 1024 <= port <= 65535:
            return {"ok": False, "message": "1024 ~ 65535 사이로 넣어 주세요."}
        old = core.settings["port"]
        core.settings["port"] = port
        self._server.restart()
        if self._server.error:
            core.settings["port"] = old
            self._server.restart()
            return {"ok": False, "message": f"{port}번은 다른 프로그램이 쓰고 있어요."}
        core.save_settings()
        return {"ok": True}

    def new_token(self):
        import secrets
        core.settings["token"] = secrets.token_urlsafe(6)
        core.save_settings()
        return {"ok": True}

    # ── 목소리 복제 ──
    def add_clone(self, name):
        import webview
        try:
            kind = webview.FileDialog.OPEN
        except AttributeError:
            kind = webview.OPEN_DIALOG
        picked = self._window.create_file_dialog(kind, allow_multiple=False,
                                                 file_types=("음성 파일 (*.wav;*.mp3;*.flac;*.ogg)", "모든 파일 (*.*)"))
        if not picked:
            return {"ok": False, "cancel": True}
        path = picked[0] if isinstance(picked, (list, tuple)) else picked
        return _result(lambda: {"voice": clone.add(path, name)}, "등록하지 못했어요")

    # ── 텔레그램 ──
    def tg_info(self):
        if _hidden:
            return {"hidden": True}
        i = self._tg.info()
        i["qr"] = self._qr_for(i["link"])
        return i

    def tg_set_token(self, token):
        token = (token or "").strip()
        if not token:
            return {"ok": False, "message": "토큰을 붙여 넣어 주세요."}

        def connect():
            name = self._server.run(telegram_bot.check_token(token), 20)
            telegram_bot.save_token(token)
            self._tg.username = ""
            self._tg.start()
            return {"username": name}
        return _result(connect, "텔레그램에 연결하지 못했어요")

    def tg_clear(self):
        self._tg.stop()
        telegram_bot.save_token("")
        core.settings["telegram_chats"] = {}
        core.save_settings()

    def tg_remove_chat(self, cid):
        telegram_bot.chats().pop(str(cid), None)
        core.save_settings()

    def tg_new_code(self):
        core.settings["telegram_pair"] = ""
        telegram_bot.pair_code()

    def tg_open_botfather(self):
        import webbrowser
        webbrowser.open("https://t.me/BotFather")

    # ── PC 소리 녹음 (목소리 복제용) ──
    def rec_devices(self):
        return recorder.loopback_devices()

    def rec_start(self, device):
        return _result(lambda: recorder.recorder.start(device or ""), "녹음을 시작하지 못했어요")

    def rec_stop(self):
        return _result(lambda: {"last": recorder.recorder.stop()}, "녹음을 저장하지 못했어요")

    def rec_status(self):  # 녹음 중에는 숨겨도 계속 (자동 멈춤 확인용)
        return recorder.recorder.status()

    def rec_play(self):
        last = recorder.recorder.last
        if last and os.path.exists(last["path"]):
            recorder.play_file(last["path"])
            return {"ok": True}
        return {"ok": False, "message": "들을 녹음이 없어요"}

    def rec_register(self, name):
        last = recorder.recorder.last
        if not last or not os.path.exists(last["path"]):
            return {"ok": False, "message": "먼저 녹음해 주세요"}
        return _result(lambda: {"voice": clone.add(last["path"], name or "PC 녹음 " + last["name"][-10:-4])},
                       "등록하지 못했어요")

    def rec_folder(self):
        os.makedirs(recorder.RECORD_DIR, exist_ok=True)
        os.startfile(recorder.RECORD_DIR)

    def remove_clone(self, vid):
        clone.remove(vid)

    def rename_clone(self, vid, name):
        clone.rename(vid, name)

    def clone_preview(self, vid, text, preset):
        return self._do(core.say(text or "안녕, 나야. 오늘 하루는 어땠니?", preset or "plain", 100, force=True, voice=f"clone:{vid}"))

    def open_folder(self):
        os.startfile(core.APP_DIR)

    def hide(self):
        hide_to_tray()

    def quit(self):
        quit_app()


# ───────────────────────── 창 · 알림 영역 ─────────────────────────
_window = None
_tray = None
_quitting = False
_hidden = "--tray" in sys.argv


def show_window():
    """알림 영역 아이콘 클릭 · 두 번째 실행 시: 숨긴 창을 다시 맨 앞으로."""
    global _hidden
    if not _window:
        return
    _hidden = False
    _window.show()
    _window.restore()
    try:  # 다른 창 뒤에 깔리지 않게 앞으로 가져옴
        hwnd = user32.FindWindowW(None, core.APP_NAME)
        if hwnd:
            user32.ShowWindow(hwnd, 9)  # SW_RESTORE
            user32.SetForegroundWindow(hwnd)
    except Exception:
        pass


def hide_to_tray():
    """창을 숨기고 알림 영역에서 계속 받음. 처음 한 번은 어디로 갔는지 알려 줌."""
    global _hidden
    if not _window:
        return
    _hidden = True
    _window.hide()
    if not core.settings.get("tray_notice_shown") and _tray:
        try:
            _tray.notify("백그라운드에서 계속 실행 중입니다. 시계 옆 알림 영역의 유령 아이콘을 누르면 창이 다시 열려요.",
                         core.APP_NAME)
        except Exception:
            pass
        core.settings["tray_notice_shown"] = True
        core.save_settings()


def quit_app():
    global _quitting
    _quitting = True
    try:
        recorder.recorder.stop()
    except Exception:
        pass
    core.player.stop()
    if _tray:
        _tray.stop()
    if _window:
        _window.destroy()


def refresh_tray():
    if _tray:
        _tray.update_menu()


def icon_image():
    from PIL import Image
    path = core.resource_path("assets", "icon.ico")
    return Image.open(path)


def start_tray():
    global _tray
    import pystray
    from pystray import Menu, MenuItem as Item

    def toggle_pause(icon, item):
        core.settings["paused"] = not core.settings["paused"]
        core.save_settings()

    _tray = pystray.Icon("DokkaebiVoice", icon_image(), core.APP_NAME, menu=Menu(
        Item("열기", lambda: show_window(), default=True),
        Item("받기 일시정지", toggle_pause, checked=lambda i: core.settings["paused"]),
        Item("재생 멈추기", lambda: core.player.stop()),
        Menu.SEPARATOR,
        Item("끝내기", lambda: quit_app()),
    ))
    threading.Thread(target=_tray.run, name="tray", daemon=True).start()


def ask_running_instance_to_show():
    """이미 실행 중이면 그 창을 앞으로 (로컬에서만 받는 /api/show)."""
    try:
        ctx = ssl.create_default_context()
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
        req = urllib.request.Request(f"https://localhost:{core.settings['port']}/api/show", data=b"{}", method="POST")
        urllib.request.urlopen(req, timeout=3, context=ctx).read()
        return True
    except Exception:
        return False


def selftest():
    import time
    import numpy as np
    report = []
    for mod in ("numpy", "sounddevice", "soundfile", "edge_tts", "aiohttp", "cryptography", "qrcode",
                "webview", "pystray", "PIL", "parselmouth", "torch", "torchaudio.functional"):
        try:
            __import__(mod)
            report.append(f"ok   {mod}")
        except Exception as e:
            report.append(f"FAIL {mod}: {e}")
    try:
        x = np.sin(np.arange(24000) / 24000 * 2 * np.pi * 220).astype("float32")
        for pid in core.BASE_PRESETS:
            core._render(x, 24000, pid, 0.5)
        for k, (_n, f) in fx.SFX.items():
            f(24000)
        report.append("ok   목소리 효과 6종 · 효과음 3종")
    except Exception as e:
        report.append(f"FAIL 효과: {e}")
    try:
        core.qr_svg("https://example")
        report.append("ok   QR")
    except Exception as e:
        report.append(f"FAIL QR: {e}")
    report.append(f"     스피커 {len(core.output_devices())}개")
    try:
        __import__("pyaudiowpatch")
        report.append(f"ok   PC 소리 녹음 (루프백 장치 {len(recorder.loopback_devices())}개)")
    except Exception as e:
        report.append(f"FAIL PC 소리 녹음: {e}")
    try:
        t = time.time()
        clone.model()
        x = np.sin(np.arange(48000) / 24000 * 2 * np.pi * 150).astype("float32") * 0.3
        se = clone._se(x, 24000)
        y, _ = clone._convert(x, 24000, se, se)
        report.append(f"ok   목소리 복제 모델 ({time.time() - t:.1f}초)")
    except Exception as e:
        report.append(f"FAIL 목소리 복제: {e}")
    for p in (("static", "index.html"), ("ui", "app.html"), ("assets", "icon.ico"),
              ("models", "openvoice_v2", "converter", "checkpoint.pth"), ("models", "wavmark", clone.WATERMARK)):
        report.append(("ok   " if os.path.exists(core.resource_path(*p)) else "FAIL ") + "/".join(p))
    out = os.path.join(os.environ.get("TEMP", "."), "DokkaebiVoice-selftest.txt")
    with open(out, "w", encoding="utf-8") as f:
        f.write("\n".join(report) + "\n")
    print("\n".join(report))


def main():
    global _window
    if "--selftest" in sys.argv:
        selftest()
        return
    kernel32.CreateMutexW(None, False, "Local\\DokkaebiVoice.SingleInstance")
    if kernel32.GetLastError() == 183:  # ERROR_ALREADY_EXISTS
        if not ask_running_instance_to_show():
            user32.MessageBoxW(None, "도깨비 목소리가 이미 실행 중입니다.\n시계 옆 알림 영역의 아이콘을 눌러 주세요.", core.APP_NAME, 0x40)
        return
    setup_error_log()

    import webview

    server = core.Server()
    server.ready.wait(20)
    clone.preload()
    api = Api(server)
    api._tg.start()  # 텔레그램 봇 (토큰이 있으면)
    tray_only = "--tray" in sys.argv
    _window = webview.create_window(
        core.APP_NAME, core.resource_path("ui", "app.html"), js_api=api,
        width=880, height=760, min_size=(720, 560), background_color="#ECECEE", hidden=tray_only)
    api._window = _window
    core.on_show = show_window

    def on_closing():
        if not _quitting and core.settings.get("close_to_tray", True):
            hide_to_tray()
            return False  # 닫지 않고 숨김 → 알림 영역에서 계속 받음
        return True

    _window.events.closing += on_closing
    start_tray()
    webview.start(private_mode=False, storage_path=os.path.join(core.APP_DIR, "webview"))
    core.player.stop()
    if _tray:
        _tray.stop()
    os._exit(0)


if __name__ == "__main__":
    main()
