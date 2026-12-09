"""텔레그램으로 어디서나 보내기.

폰에는 텔레그램 앱만 있으면 됩니다 (같은 와이파이·인증서 경고 필요 없음).
PC가 텔레그램 서버에 먼저 접속해 새 메시지를 받아 오는 방식(롱 폴링)이라 PC를 인터넷에 열지 않습니다.

- 글자 → 지금 고른 목소리로 재생 (문장부호 감정 표현 그대로)
- 음성 메시지(마이크 버튼) → 엄마·아빠 목소리를 변조해 재생
- 아래 버튼: 목소리 고르기 · 자주 쓰는 말 · 효과음 · 볼륨 · 멈추기
연결은 PC 화면의 QR(t.me/봇이름?start=연결코드)로 한 번만. 연결 안 된 사람의 메시지는 무시합니다.
봇 토큰은 Windows DPAPI 로 암호화해 이 PC·이 사용자만 풀 수 있게 저장합니다.
"""
import asyncio
import base64
import ctypes
import ctypes.wintypes as wt
import secrets

import aiohttp

import core
import fx

API = "https://api.telegram.org"


# ───────────────────────── 토큰 암호화 (DPAPI) ─────────────────────────
class _Blob(ctypes.Structure):
    _fields_ = [("cbData", wt.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]


def _crypt(data: bytes, protect: bool) -> bytes:
    buf = ctypes.create_string_buffer(data, len(data))
    src = _Blob(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char)))
    dst = _Blob()
    fn = ctypes.windll.crypt32.CryptProtectData if protect else ctypes.windll.crypt32.CryptUnprotectData
    if not fn(ctypes.byref(src), None, None, None, None, 0, ctypes.byref(dst)):
        raise OSError("DPAPI 실패")
    try:
        return ctypes.string_at(dst.pbData, dst.cbData)
    finally:
        ctypes.windll.kernel32.LocalFree(dst.pbData)


def save_token(token: str):
    core.settings["telegram_token_enc"] = base64.b64encode(_crypt(token.encode(), True)).decode() if token else ""
    core.save_settings()


def load_token() -> str:
    enc = core.settings.get("telegram_token_enc", "")
    if not enc:
        return ""
    try:
        return _crypt(base64.b64decode(enc), False).decode()
    except Exception:
        return ""


# ───────────────────────── 버튼 ─────────────────────────
BTN_PHRASES = "💬 자주 쓰는 말"
BTN_SFX = "🔊 효과음"
BTN_STOP = "⏹ 멈추기"
BTN_VOL = "🔉 볼륨"


def main_keyboard():
    names = [v["name"] for v in core.BASE_PRESETS.values()]
    rows = [names[i:i + 3] for i in range(0, len(names), 3)]
    rows.append([BTN_PHRASES, BTN_SFX])
    rows.append([BTN_VOL, BTN_STOP])
    return {"keyboard": [[{"text": t} for t in r] for r in rows], "resize_keyboard": True, "is_persistent": True,
            "input_field_placeholder": "보낼 말 (! 세게 · ? 묻듯이 · , 쉬고 · … 여운)"}


def chats():
    return core.settings.setdefault("telegram_chats", {})  # chat_id(str) → {"name", "preset", "volume"}


def pair_code():
    if not core.settings.get("telegram_pair"):
        core.settings["telegram_pair"] = secrets.token_hex(4)
        core.save_settings()
    return core.settings["telegram_pair"]


class TelegramBot:
    def __init__(self, server):
        self.server = server  # core.Server (asyncio 루프를 같이 씀)
        self.task = None
        self.username = ""
        self.status = "꺼짐"
        self.error = ""

    # ── 시작·중지 ──
    def start(self):
        self.stop()
        token = load_token()
        if not token:
            self.status, self.username = "꺼짐", ""
            return
        self.task = asyncio.run_coroutine_threadsafe(self._run(token), self.server.loop)

    def stop(self):
        if self.task:
            self.task.cancel()
            self.task = None
        self.status = "꺼짐"

    async def _call(self, session, token, method, **kw):
        async with session.post(f"{API}/bot{token}/{method}", json=kw) as r:
            return await r.json()

    async def _run(self, token):
        offset = 0
        backoff = 2
        timeout = aiohttp.ClientTimeout(total=70)
        async with aiohttp.ClientSession(timeout=timeout) as s:
            while True:
                try:
                    if not self.username:
                        me = await self._call(s, token, "getMe")
                        if not me.get("ok"):
                            self.status, self.error = "오류", "봇 토큰이 맞지 않아요. 다시 넣어 주세요."
                            return
                        self.username = me["result"]["username"]
                        await self._call(s, token, "setMyCommands", commands=[
                            {"command": "start", "description": "버튼 다시 보기"},
                            {"command": "stop", "description": "재생 멈추기"}])
                    self.status, self.error = "연결됨", ""
                    res = await self._call(s, token, "getUpdates", offset=offset, timeout=50,
                                           allowed_updates=["message", "callback_query"])
                    if not res.get("ok"):
                        raise RuntimeError(res.get("description", "getUpdates 실패"))
                    backoff = 2
                    for u in res["result"]:
                        offset = u["update_id"] + 1
                        try:
                            await self._handle(s, token, u)
                        except Exception as e:  # 한 메시지 오류로 봇이 멈추지 않게
                            core.note("오류", "", f"텔레그램 처리 실패: {e}"[:150])
                except asyncio.CancelledError:
                    raise
                except Exception as e:
                    self.status, self.error = "다시 연결 중", f"텔레그램 연결 문제: {e}"[:150]
                    await asyncio.sleep(backoff)
                    backoff = min(backoff * 2, 60)

    # ── 메시지 처리 ──
    async def _reply(self, s, token, chat_id, text, markup=None):
        kw = {"chat_id": chat_id, "text": text}
        if markup is not None:
            kw["reply_markup"] = markup
        await self._call(s, token, "sendMessage", **kw)

    async def _handle(self, s, token, u):
        if "callback_query" in u:
            return await self._callback(s, token, u["callback_query"])
        m = u.get("message") or {}
        chat_id = str(m.get("chat", {}).get("id", ""))
        if not chat_id or m.get("chat", {}).get("type") != "private":
            return
        text = (m.get("text") or "").strip()
        who = m.get("from", {})
        name = (who.get("first_name", "") + " " + who.get("last_name", "")).strip() or who.get("username", "") or "텔레그램"

        # 연결(짝짓기): /start <코드> 또는 코드만 보내기
        code = text.split(" ", 1)[1].strip() if text.startswith("/start ") else text
        if chat_id not in chats():
            if code and secrets.compare_digest(code.encode(), pair_code().encode()):
                chats()[chat_id] = {"name": name, "preset": core.settings["default_preset"], "volume": 100}
                core.settings["telegram_pair"] = secrets.token_hex(4)  # 한 번 쓴 연결 코드는 바로 바뀜
                core.save_settings()
                core.note("연결", "", f"텔레그램 연결: {name}", "텔레그램")
                await self._reply(s, token, chat_id,
                                  f"✅ {core.APP_NAME}와 연결됐어요!\n\n글자를 보내면 PC에서 무서운 목소리로 나오고, "
                                  "🎤 음성 메시지를 보내면 목소리를 변조해 틀어 줍니다.\n아래 버튼으로 목소리를 고르세요.",
                                  main_keyboard())
            else:
                await self._reply(s, token, chat_id, "PC의 도깨비 목소리 → 📱 폰 연결 → 텔레그램 QR 코드로 연결해 주세요.")
            return

        c = chats()[chat_id]
        c["name"] = name
        tag = f"텔레그램 · {name}"
        if text in ("/start", "/help"):
            return await self._reply(s, token, chat_id, "아래 버튼으로 목소리를 고르고 글이나 음성 메시지를 보내세요.", main_keyboard())
        if text in ("/stop", BTN_STOP):
            core.player.stop()
            return await self._reply(s, token, chat_id, "⏹ 멈췄어요")
        for pid, b in core.BASE_PRESETS.items():
            if text == b["name"]:
                c["preset"] = pid
                core.save_settings()
                return await self._reply(s, token, chat_id, f"{b['name']} 목소리로 바꿨어요. 이제 보낼 말을 적으세요.")
        if text == BTN_PHRASES:
            ph = core.settings["phrases"][:30]
            if not ph:
                return await self._reply(s, token, chat_id, "자주 쓰는 말이 없어요. PC에서 추가해 주세요.")
            kb = [[{"text": p[:60], "callback_data": f"p:{i}"}] for i, p in enumerate(ph)]
            return await self._reply(s, token, chat_id, f"누르면 바로 나와요 ({core.BASE_PRESETS[c['preset']]['name']})",
                                     {"inline_keyboard": kb})
        if text == BTN_SFX:
            kb = [[{"text": n, "callback_data": f"s:{k}"} for k, (n, _f) in fx.SFX.items()]]
            return await self._reply(s, token, chat_id, "효과음", {"inline_keyboard": kb})
        if text == BTN_VOL:
            kb = [[{"text": f"{'● ' if c.get('volume', 100) == v else ''}{v}%", "callback_data": f"v:{v}"} for v in (30, 50, 70, 100)]]
            return await self._reply(s, token, chat_id, "볼륨 (PC 최대 볼륨 안에서)", {"inline_keyboard": kb})

        # 음성 메시지 / 오디오 파일
        media = m.get("voice") or m.get("audio")
        if media:
            info = await self._call(s, token, "getFile", file_id=media["file_id"])
            if not info.get("ok"):
                return await self._reply(s, token, chat_id, "⚠️ 음성을 받지 못했어요")
            async with s.get(f"{API}/file/bot{token}/{info['result']['file_path']}") as r:
                data = await r.read()
            try:
                sec = await core.say_recording(data, c["preset"], c.get("volume", 100), tag)
                return await self._reply(s, token, chat_id, f"🔊 재생 ({sec}초)")
            except core.Refused as e:
                return await self._reply(s, token, chat_id, f"⚠️ {e}")

        if text and not text.startswith("/"):
            try:
                sec = await core.say(text, c["preset"], c.get("volume", 100), tag)
                await self._reply(s, token, chat_id, f"🔊 {core.BASE_PRESETS[c['preset']]['name']} 재생 ({sec}초)")
            except core.Refused as e:
                await self._reply(s, token, chat_id, f"⚠️ {e}")

    async def _callback(self, s, token, q):
        chat_id = str(q.get("message", {}).get("chat", {}).get("id", ""))
        await self._call(s, token, "answerCallbackQuery", callback_query_id=q["id"])
        if chat_id not in chats():
            return
        c = chats()[chat_id]
        tag = f"텔레그램 · {c.get('name', '')}"
        kind, _, val = (q.get("data") or "").partition(":")
        try:
            if kind == "p":
                ph = core.settings["phrases"]
                i = int(val)
                if 0 <= i < len(ph):
                    sec = await core.say(ph[i], c["preset"], c.get("volume", 100), tag)
                    await self._reply(s, token, chat_id, f"🔊 “{ph[i][:30]}” ({sec}초)")
            elif kind == "s":
                await core.play_sfx(val, c.get("volume", 100), tag)
                await self._reply(s, token, chat_id, f"🔊 {fx.SFX.get(val, ('효과음',))[0]}")
            elif kind == "v":
                c["volume"] = max(10, min(100, int(val)))
                core.save_settings()
                await self._reply(s, token, chat_id, f"🔉 볼륨 {c['volume']}%")
        except core.Refused as e:
            await self._reply(s, token, chat_id, f"⚠️ {e}")

    # ── 설정 창용 ──
    def info(self):
        return {"has_token": bool(core.settings.get("telegram_token_enc")), "status": self.status, "error": self.error,
                "username": self.username,
                "link": f"https://t.me/{self.username}?start={pair_code()}" if self.username else "",
                "chats": [{"id": k, "name": v.get("name", ""), "preset": core.BASE_PRESETS.get(v.get("preset"), {}).get("name", "")}
                          for k, v in chats().items()]}


async def check_token(token):
    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=15)) as s:
        async with s.get(f"{API}/bot{token}/getMe") as r:
            j = await r.json()
    if not j.get("ok"):
        raise core.Refused("봇 토큰이 맞지 않아요. BotFather 가 준 토큰 전체를 붙여 넣어 주세요.")
    return j["result"]["username"]
