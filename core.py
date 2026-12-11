"""도깨비 목소리 — 핵심: 설정, 목소리 만들기, 재생, 폰 접속용 HTTPS 서버.

app.py(창·트레이)가 이 모듈을 불러 씁니다. 서버는 별도 스레드의 asyncio 루프에서 돕니다.
"""
import asyncio
import collections
import datetime
import io
import ipaddress
import json
import os
import queue
import re
import secrets
import socket
import ssl
import sys
import threading

import edge_tts
import numpy as np
import sounddevice as sd
import soundfile as sf
from aiohttp import web

import fx

APP_NAME = "도깨비 목소리"
VERSION = "1.7.0"
APP_DIR = os.path.join(os.environ.get("APPDATA", os.path.expanduser("~")), "DokkaebiVoice")
SETTINGS_PATH = os.path.join(APP_DIR, "settings.json")
os.makedirs(APP_DIR, exist_ok=True)


def resource_path(*parts):
    """실행 파일(.exe)로 묶었을 때도 ui·static 폴더를 찾도록."""
    base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(base, *parts)


# ───────────────────────── 목소리 ─────────────────────────
VOICES = [
    ("ko-KR-InJoonNeural", "남자 · 인준"),
    ("ko-KR-HyunsuMultilingualNeural", "남자 · 현수"),
    ("ko-KR-SunHiNeural", "여자 · 선희"),
]
# 사용자가 설정 창에서 바꿀 수 있는 값
#   pitch 음높이(반음) · formant 굵기(1 보통, 작을수록 몸집 큰 목소리) · intonation 억양 폭(0 단조 ~ 2 과장)
#   speed 말 속도(%) · pause 문장 사이 쉼(초) · space 울림(1 = 기본)
# hz 는 edge-tts 자체 음높이 (고정)
BASE_PRESETS = {
    "monster": dict(name="👹 괴물", desc="낮고 굵은 괴물 — 억양을 눌러 위협적으로", voice="ko-KR-InJoonNeural", hz=0,
                    speed=-10, pitch=-6, formant=0.8, intonation=0.6, pause=0.5, space=1.0),
    "whisper": dict(name="🤫 속삭임", desc="바로 귀 옆에서 속삭임 (좌우로 움직임)", voice="ko-KR-SunHiNeural", hz=0,
                    speed=-20, pitch=0, formant=1.0, intonation=1.0, pause=0.6, space=1.0),
    "ghost": dict(name="👻 유령", desc="숨소리가 섞인 가녀린 유령", voice="ko-KR-SunHiNeural", hz=0,
                  speed=-20, pitch=1, formant=1.08, intonation=1.3, pause=0.7, space=1.0),
    "demon": dict(name="😈 악마", desc="낮은 목소리가 겹친 악마", voice="ko-KR-InJoonNeural", hz=0,
                  speed=-10, pitch=-4, formant=0.82, intonation=0.7, pause=0.5, space=1.0),
    "fairy": dict(name="🧚 요정", desc="칭찬할 때 쓰는 밝은 요정", voice="ko-KR-SunHiNeural", hz=0,
                  speed=0, pitch=3, formant=1.12, intonation=1.35, pause=0.25, space=1.0),
    "plain": dict(name="🔈 기본", desc="효과 없는 보통 목소리", voice="ko-KR-InJoonNeural", hz=0,
                  speed=0, pitch=0, formant=1.0, intonation=1.0, pause=0.2, space=0.0),
}
TUNABLE = ("voice", "speed", "pitch", "formant", "intonation", "pause", "space")
FX_VERSION = 2  # 1.1.0 에서 효과를 새로 짬 → 예전 조절값은 초기화


def preset_params(pid, s=None):
    s = s or settings
    p = dict(BASE_PRESETS[pid])
    p.update({k: v for k, v in s.get("presets", {}).get(pid, {}).items() if k in TUNABLE})
    return p


def chain_for(pid, p, recorded=False):
    st, fm, it = float(p["pitch"]), float(p["formant"]), float(p["intonation"])
    sp = max(0.0, min(2.0, float(p["space"])))
    # 글자는 edge-tts 가 말 속도를 처리, 녹음은 여기서 길이를 바꿈
    dur = 1 / max(0.5, 1 + float(p["speed"]) / 100) if recorded else 1.0
    w = lambda v: v * sp  # 울림 배율
    shp = ("shape", st, fm, it, dur)
    if pid == "monster":
        c = [shp, ("eq", 70, 4.0), ("drive", 1.6), ("reverb", 0.7, w(0.16))]
    elif pid == "whisper":
        c = [shp, ("whisper", 0.12), ("eq", 150, 2.0), ("reverb", 0.35, w(0.08)), ("pan", 0.12)]
    elif pid == "ghost":
        c = [shp, ("breath", 0.4), ("tremolo", 4.5, 0.18), ("eq", 120, 2.0), ("reverb", 1.6, w(0.22)), ("pan", 0.06)]
    elif pid == "demon":
        c = [("layer", [(st, fm, 1.0), (st - 12, fm * 0.88, 0.6), (st + 7, fm * 1.05, 0.18)], dur),
             ("ringmod", 35, 0.12), ("eq", 70, 4.0), ("drive", 2.0), ("reverb", 0.9, w(0.16))]
    elif pid == "fairy":
        c = [shp, ("eq", 100, 2.0), ("reverb", 0.8, w(0.12))]
    else:
        c = [shp] + ([("reverb", 0.8, w(0.12))] if sp > 0 else [])
    return [op for op in c if not (op[0] == "reverb" and op[2] <= 0)]


DEFAULT_PHRASES = [
    "양치할 시간이야… 안 하면… 내가 이빨을 가져간다…",
    "밥 남기는 아이… 어디 있지…? 다 보고 있어…",
    "이제 잘 시간이야… 안 자는 아이는… 데리러 간다…",
    "장난감… 정리해…. 지금…",
    "엄마 아빠 말… 잘 들어야지…?",
    "동생이랑 싸우는 소리… 다 들었어…",
    "텔레비전… 끄고… 숙제해…",
    "오늘 정말 착했어. 요정이 다 보고 있었단다.",
]

DEFAULTS = {
    "token": "",
    "port": 8765,
    "default_preset": "monster",
    "max_volume": 80,        # PC 최대 볼륨(%) — 폰 볼륨은 이 안에서 조절
    "output_device": "",     # 비우면 Windows 기본 스피커
    "lead_silence": 0.3,     # 블루투스 스피커가 첫 음절을 먹지 않게
    "presets": {},
    "phrases": DEFAULT_PHRASES,
    "close_to_tray": True,
    "paused": False,
    "emotion": 1.0,          # 문장부호 감정 표현 세기 (0 = 끔, 1 = 보통, 2 = 과장)
}


def load_settings():
    s = dict(DEFAULTS)
    try:
        with open(SETTINGS_PATH, encoding="utf-8") as f:
            s.update(json.load(f))
    except (OSError, ValueError):
        pass
    if not s["token"]:
        s["token"] = secrets.token_urlsafe(6)
    if s.get("fx_version") != FX_VERSION:
        s["presets"] = {}
        s["fx_version"] = FX_VERSION
    return s


_save_lock = threading.Lock()


def save_settings():
    """설정 창·텔레그램·트레이가 동시에 저장해도 파일이 깨지지 않게 한 번에 하나씩."""
    with _save_lock:
        for _ in range(3):
            try:
                data = json.dumps(settings, ensure_ascii=False, indent=2)
                break
            except RuntimeError:  # 다른 스레드가 바꾸는 중 — 다시
                continue
        tmp = SETTINGS_PATH + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            f.write(data)
        os.replace(tmp, SETTINGS_PATH)


settings = load_settings()
save_settings()


# ───────────────────────── 기록 ─────────────────────────
history = collections.deque(maxlen=60)
clients = {}  # ip → {"last": 시각, "kind": "아이폰"…}


def device_kind(ua, ip):
    if ip in ("127.0.0.1", "::1"):
        return "이 PC"
    ua = ua or ""
    for key, name in (("iPhone", "아이폰"), ("iPad", "아이패드"), ("Android", "안드로이드"),
                      ("Macintosh", "Mac"), ("Windows", "Windows PC")):
        if key in ua:
            return name
    return "기기"


def note(kind, preset, text, who="이 창"):
    history.appendleft({"time": datetime.datetime.now().strftime("%H:%M:%S"), "kind": kind,
                        "preset": BASE_PRESETS.get(preset, {}).get("name", preset), "text": text, "who": who})


# ───────────────────────── 재생 ─────────────────────────
_dev_lock = threading.Lock()


def refresh_devices():
    """PortAudio 장치 목록 새로 읽기 — 프로그램을 켠 뒤 연결한 블루투스 스피커도 보이게.
    재생 중에는 하지 않음 (스트림이 끊기므로)."""
    with _dev_lock:
        if player.playing:
            return False
        try:
            sd._terminate()
        finally:
            sd._initialize()
        return True


def output_devices(refresh=False):
    """MME 장치만 (같은 스피커가 여러 번 보이지 않게)."""
    if refresh:
        refresh_devices()
    out = []
    try:
        mme = next(i for i, h in enumerate(sd.query_hostapis()) if h["name"] == "MME")
        for d in sd.query_devices():
            if d["hostapi"] == mme and d["max_output_channels"] > 0 and "Mapper" not in d["name"] and "매퍼" not in d["name"]:
                out.append(d["name"])
    except Exception:
        pass
    return out


def device_index(name):
    if not name:
        return None
    for i, d in enumerate(sd.query_devices()):
        if d["name"] == name and d["max_output_channels"] > 0:
            return i
    return None


class Player:
    def __init__(self):
        self.q = queue.Queue()
        self.gen = 0
        self.playing = False
        threading.Thread(target=self._run, name="player", daemon=True).start()

    def add(self, data, sr):
        self.q.put((self.gen, data, sr))

    def stop(self):
        self.gen += 1
        while True:
            try:
                self.q.get_nowait()
            except queue.Empty:
                break
        sd.stop()

    def _run(self):
        while True:
            g, data, sr = self.q.get()
            if g != self.gen:
                continue
            want = settings["output_device"]
            dev = device_index(want)
            if want and dev is None:  # 블루투스를 나중에 켰거나 다시 연결됨 → 목록 새로 읽고 한 번 더
                refresh_devices()
                dev = device_index(want)
                if dev is None:
                    note("오류", "", f"스피커 '{want}' 를 찾지 못해 Windows 기본 스피커로 재생합니다. 블루투스 연결을 확인하세요.")
            self.playing = True
            try:
                with _dev_lock:
                    sd.play(data, sr, device=dev)
                sd.wait()
            except Exception as e:
                note("오류", "", f"재생 실패: {e}")
            finally:
                self.playing = False


player = Player()


# ───────────────────────── 만들기 ─────────────────────────
def _vol(v):
    try:
        v = max(0.0, min(100.0, float(v))) / 100
    except (TypeError, ValueError):
        v = 0.8
    return v * settings["max_volume"] / 100


def _pid(p):
    return p if p in BASE_PRESETS else settings["default_preset"]


# ── 문장부호 → 감정 표현 ──
#   !  세게: 더 크고, 조금 높고 빠르게, 억양 폭을 넓게      ?  묻듯이: 끝을 올림
#   ,  잠깐 쉬었다가                                      …  여운: 느려지며 작아짐, 길게 쉼
#   .  단호하게: 끝을 살짝 내림                           !! ?? 처럼 겹치면 더 강하게
CHUNK = re.compile(r"([^,.!?…~\n]+)([,.!?…~\n\s]*)")


def split_chunks(text):
    text = re.sub(r"\.{2,}", "…", text)
    out = []
    for m in CHUNK.finditer(text):
        body, punct = m.group(1).strip(), m.group(2).strip()
        if not re.search(r"[0-9A-Za-z가-힣]", body):
            continue
        if "?" in punct:
            kind = "question"
        elif "!" in punct:
            kind = "exclaim"
        elif "…" in punct:
            kind = "trail"
        elif punct.startswith(","):
            kind = "comma"
        else:
            kind = "period"
        strong = punct.count("!") + punct.count("?") >= 2
        out.append((body + (punct or "."), kind, strong))
    return out[:30] or [(text, "period", False)]


def _pause_after(kind, base):
    return {"comma": max(0.15, 0.5 * base), "exclaim": 0.8 * base, "trail": 1.6 * base + 0.2}.get(kind, base)


def _edge_adjust(kind, strong, s):
    """edge-tts 에 줄 속도(%)·음높이(Hz)·크기(%) 보정."""
    k = s * (1.5 if strong else 1.0)
    if kind == "exclaim":
        return int(8 * k), int(12 * k), int(20 * k)
    if kind == "trail":
        return int(-10 * k), 0, 0
    return 0, 0, 0


def emote(x, sr, kind, strong, s):
    """문장 조각에 감정 입히기 (s: 세기 0~2)."""
    if s <= 0:
        return x
    k = s * (1.5 if strong else 1.0)
    if kind == "exclaim":
        rms0 = np.sqrt(np.mean(x ** 2)) + 1e-9
        x = fx.shape(x, sr, 1.5 * k, 1.0, 1 + 0.35 * k, 1.0)
        x = fx.drive(x, sr, 1 + 0.6 * k)  # 힘준 목소리 (살짝 거칠게)
        x = x * (rms0 / (np.sqrt(np.mean(x ** 2)) + 1e-9)) * 10 ** (4.5 * k / 20)  # 원래 크기 +4.5dB(겹치면 +6.8dB)
    elif kind == "question":
        x = fx.pitch_curve(x, sr, 4.5 * k, portion=0.3)
    elif kind == "trail":
        x = x * np.linspace(1.0, max(0.4, 1 - 0.35 * k), len(x))
    elif kind == "period":
        x = fx.pitch_curve(x, sr, -1.5 * k, portion=0.25)
    return x


async def _tts_one(text, p, rate_d=0, hz_d=0, vol_d=0):
    c = edge_tts.Communicate(text, p["voice"], rate=f"{int(p['speed']) + rate_d:+d}%",
                             pitch=f"{int(p['hz']) + hz_d:+d}Hz", volume=f"{vol_d:+d}%")
    buf = bytearray()
    try:
        async for ch in c.stream():
            if ch["type"] == "audio":
                buf += ch["data"]
    except edge_tts.exceptions.NoAudioReceived:
        pass  # 읽을 글자가 없음 (기호만 등) → 아래에서 무음 처리
    if not buf:  # 읽을 수 없는 글자(이모지·기호만 등)
        return np.zeros(2400, dtype=np.float32), 24000
    x, sr = sf.read(io.BytesIO(bytes(buf)), dtype="float32")
    return (x.mean(axis=1) if x.ndim > 1 else x), sr


def _assemble(parts, chunks, p, s):
    sr = parts[0][1]
    out = []
    cloned = is_clone_voice(p["voice"])
    for i, ((x, _sr), (_t, kind, strong)) in enumerate(zip(parts, chunks)):
        x = fx.trim_silence(np.asarray(x, dtype=np.float64), sr)
        if cloned:  # 🧬 복제 목소리: 음색을 참고 음성처럼 바꾼 뒤 감정 입히기
            import clone
            x = clone.convert_tts_chunk(x, sr, p["voice"])
        try:
            x = emote(x, sr, kind, strong, s)
        except Exception as e:  # 감정 처리에 실패해도 말은 나오게
            note("오류", "", f"감정 표현 실패: {e}")
        out.append(x)
        if i < len(parts) - 1:
            out.append(np.zeros(int(_pause_after(kind, max(0.0, float(p["pause"]))) * sr)))
    y = np.concatenate(out)
    if cloned:
        import clone
        y = clone.watermark(y, sr)
    return y, sr


def is_clone_voice(v):
    return isinstance(v, str) and v.startswith("clone:")


def run_tts_plain(text, p):
    """감정 없이 한 번에 읽기 (복제용 기준 음성 만들 때, 다른 스레드에서)."""
    x, sr = asyncio.run(_tts_one(text, p))
    return fx.trim_silence(np.asarray(x, dtype=np.float64), sr), sr


async def _tts(text, p):
    s = max(0.0, min(2.0, float(settings.get("emotion", 1.0))))
    chunks = split_chunks(text)
    tts_p = p
    if is_clone_voice(p["voice"]):
        import clone
        tts_p = dict(p, voice=clone.base_voice_for(p["voice"]))  # 바탕은 높낮이가 비슷한 Edge 음성
    try:
        parts = await asyncio.gather(*(_tts_one(t, tts_p, *_edge_adjust(kind, strong, s)) for t, kind, strong in chunks))
    except Exception:
        raise Refused("음성 합성 실패 (PC 인터넷 연결을 확인하세요)")
    if all(len(x) <= 2400 for x, _sr in parts):
        raise Refused("읽을 수 있는 글자가 없어요")
    try:
        return await asyncio.get_running_loop().run_in_executor(None, _assemble, parts, chunks, p, s)
    except Exception as e:
        raise Refused(f"목소리 처리 실패: {e}"[:150])


def _render(x, sr, pid, volume, recorded=False):
    if sr > 24000:
        x, sr = fx.resample_sr(x, sr, 24000), 24000
    st = fx.apply_chain(x, sr, chain_for(pid, preset_params(pid), recorded))
    return fx.finalize(st, sr, volume, lead=settings["lead_silence"]), sr


class Refused(Exception):
    pass


def _check_open():
    if settings["paused"]:
        raise Refused("지금은 PC에서 받기를 꺼 두었어요")


async def say(text, preset=None, volume=100, who="이 창", force=False, voice=None):
    text = (text or "").strip()[:500]
    if not text:
        raise Refused("글자를 입력하세요")
    if not force:
        _check_open()
    pid = _pid(preset)
    p = preset_params(pid)
    if voice:
        p = dict(p, voice=voice)
    x, sr = await _tts(text, p)
    data, sr = await asyncio.get_running_loop().run_in_executor(None, _render, x, sr, pid, _vol(volume))
    player.add(data, sr)
    note("글자", pid, text, who)
    return round(len(data) / sr, 1)


async def say_recording(wav_bytes, preset=None, volume=100, who="이 창"):
    _check_open()
    try:
        x, sr = sf.read(io.BytesIO(wav_bytes), dtype="float32")
    except Exception:
        raise Refused("녹음 파일을 읽지 못했어요")
    if x.ndim > 1:
        x = x.mean(axis=1)
    if len(x) < sr * 0.3:
        raise Refused("너무 짧아요")
    pid = _pid(preset)
    x = fx.band(x, sr, lo=80)  # 폰 마이크 웅웅거림 제거
    voice = preset_params(pid)["voice"]
    if is_clone_voice(voice):  # 엄마·아빠 녹음을 복제 목소리로
        import clone
        x = await asyncio.get_running_loop().run_in_executor(None, clone.convert_recording, x, sr, voice)
    data, sr2 = await asyncio.get_running_loop().run_in_executor(None, _render, x, sr, pid, _vol(volume), True)
    player.add(data, sr2)
    note("녹음", pid, f"{len(x) / sr:.1f}초", who)
    return round(len(data) / sr2, 1)


async def play_sfx(sid, volume=100, who="이 창", force=False):
    if sid not in fx.SFX:
        raise Refused("없는 효과음")
    if not force:
        _check_open()
    sr = 24000
    st = await asyncio.get_running_loop().run_in_executor(None, fx.SFX[sid][1], sr)
    player.add(fx.finalize(st, sr, _vol(volume), lead=settings["lead_silence"]), sr)
    note("효과음", "", fx.SFX[sid][0], who)


def test_speaker():
    """고른 스피커에서 '띵동' 두 번 (볼륨은 최대 볼륨의 절반)."""
    sr = 24000
    t = np.arange(int(sr * 0.35)) / sr
    env = np.exp(-t * 6)
    tone = np.concatenate([np.sin(2 * np.pi * 880 * t) * env, np.sin(2 * np.pi * 660 * t) * env])
    st = np.stack([tone, tone], axis=1).astype(np.float32) * 0.5
    player.add(fx.finalize(st, sr, _vol(50), lead=settings["lead_silence"]), sr)


# ───────────────────────── 네트워크 ─────────────────────────
def lan_ips():
    ips = []
    try:  # 패킷은 보내지 않음 — 기본 경로의 내 IP 확인용
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("10.255.255.255", 1))
        ips.append(s.getsockname()[0])
        s.close()
    except OSError:
        pass
    try:
        for ip in socket.gethostbyname_ex(socket.gethostname())[2]:
            if ip not in ips and not ip.startswith("127."):
                ips.append(ip)
    except OSError:
        pass
    ips = [i for i in ips if not is_vpn_ip(i)]  # 집 와이파이 주소만
    return ips or ["127.0.0.1"]


def is_vpn_ip(ip):
    """100.64.0.0/10 (VPN·통신사 내부 주소) — 집 와이파이 QR 주소로 쓰지 않음."""
    try:
        return ipaddress.ip_address(ip) in ipaddress.ip_network("100.64.0.0/10")
    except ValueError:
        return False


def ensure_cert(ips):
    """폰 마이크는 HTTPS 에서만 동작 → 자체 서명 인증서 (주소가 바뀌면 다시 만듦)."""
    d = os.path.join(APP_DIR, "cert")
    os.makedirs(d, exist_ok=True)
    crt, key, tag = (os.path.join(d, n) for n in ("cert.pem", "key.pem", "ips.txt"))
    want = ",".join(sorted(ips))
    if all(os.path.exists(p) for p in (crt, key, tag)) and open(tag).read() == want:
        return crt, key
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import rsa
    from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

    k = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Dokkaebi Voice")])
    now = datetime.datetime.now(datetime.timezone.utc)
    san = [x509.DNSName("localhost"), x509.IPAddress(ipaddress.ip_address("127.0.0.1"))]
    for i in ips:
        if i == "127.0.0.1":
            continue
        try:
            san.append(x509.IPAddress(ipaddress.ip_address(i)))
        except ValueError:
            san.append(x509.DNSName(i))
    cert = (
        x509.CertificateBuilder()
        .subject_name(name).issuer_name(name).public_key(k.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - datetime.timedelta(days=1))
        .not_valid_after(now + datetime.timedelta(days=800))  # iOS 는 825일 이하만 허용
        .add_extension(x509.SubjectAlternativeName(san), critical=False)
        .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
        .sign(k, hashes.SHA256())
    )
    with open(key, "wb") as f:
        f.write(k.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                serialization.NoEncryption()))
    with open(crt, "wb") as f:
        f.write(cert.public_bytes(serialization.Encoding.PEM))
    with open(tag, "w") as f:
        f.write(want)
    return crt, key


def phone_url(host=None):
    return f"https://{host or lan_ips()[0]}:{settings['port']}/?k={settings['token']}"


def qr_svg(url):
    import qrcode
    import qrcode.image.svg
    img = qrcode.make(url, image_factory=qrcode.image.svg.SvgPathImage, box_size=10, border=2)
    return img.to_string(encoding="unicode")


# ───────────────────────── HTTPS 서버 ─────────────────────────
routes = web.RouteTableDef()
on_show = None  # app.py 가 연결: 두 번째 실행 시 창 띄우기


def is_local(req):
    return req.remote in ("127.0.0.1", "::1")


def who_of(req):
    ip = req.remote or "?"
    kind = device_kind(req.headers.get("User-Agent"), ip)
    clients[ip] = {"last": datetime.datetime.now().strftime("%m-%d %H:%M:%S"), "kind": kind}
    return kind if kind == "이 PC" else f"{kind} ({ip})"


@web.middleware
async def guard(req, handler):
    if req.path.startswith("/api/"):
        local_ok = req.path == "/api/show" and is_local(req)
        key = req.headers.get("X-Key") or req.query.get("k")
        if not local_ok and key != settings["token"]:
            return web.json_response({"ok": False, "error": "접속 키가 바뀌었어요. PC 창의 QR 코드로 다시 접속하세요."}, status=403)
    try:
        return await handler(req)
    except Refused as e:
        return web.json_response({"ok": False, "error": str(e)})


@routes.get("/")
async def index(req):
    return web.FileResponse(resource_path("static", "index.html"), headers={"Cache-Control": "no-store"})


@routes.get("/api/info")
async def info(req):
    who_of(req)
    return web.json_response({
        "ok": True, "paused": settings["paused"], "default_preset": settings["default_preset"],
        "presets": [{"id": k, "name": v["name"]} for k, v in BASE_PRESETS.items()],
        "sfx": [{"id": k, "name": v[0]} for k, v in fx.SFX.items()],
        "phrases": settings["phrases"],
    })


@routes.post("/api/say")
async def http_say(req):
    d = await req.json()
    sec = await say(d.get("text"), d.get("preset"), d.get("volume", 100), who_of(req))
    return web.json_response({"ok": True, "seconds": sec})


@routes.post("/api/voice")
async def http_voice(req):
    sec = await say_recording(await req.read(), req.query.get("preset"), req.query.get("volume", 100), who_of(req))
    return web.json_response({"ok": True, "seconds": sec})


@routes.post("/api/sfx")
async def http_sfx(req):
    d = await req.json()
    await play_sfx(d.get("id"), d.get("volume", 100), who_of(req))
    return web.json_response({"ok": True})


@routes.post("/api/stop")
async def http_stop(req):
    player.stop()
    return web.json_response({"ok": True})


@routes.post("/api/phrases")
async def http_phrases(req):
    d = await req.json()
    set_phrases(d.get("phrases"))
    return web.json_response({"ok": True, "phrases": settings["phrases"]})


@routes.post("/api/show")
async def http_show(req):
    if on_show:
        on_show()
    return web.json_response({"ok": True})


def set_phrases(lst):
    if isinstance(lst, list):
        settings["phrases"] = [str(p).strip()[:300] for p in lst if str(p).strip()][:100]
        save_settings()


class Server:
    """별도 스레드에서 asyncio 루프를 돌리며 HTTPS 서버를 띄움. 포트를 바꾸면 다시 띄움."""

    def __init__(self):
        self.loop = asyncio.new_event_loop()
        self.runner = None
        self.error = ""
        self.ready = threading.Event()
        threading.Thread(target=self._thread, name="server", daemon=True).start()

    def _thread(self):
        asyncio.set_event_loop(self.loop)
        self.loop.run_until_complete(self._start())
        self.ready.set()
        self.loop.run_forever()

    async def _start(self):
        try:
            self.cert_for = sorted(lan_ips())
            crt, key = ensure_cert(self.cert_for)
            ctx = self.ssl_ctx = ssl.create_default_context(ssl.Purpose.CLIENT_AUTH)
            ctx.load_cert_chain(crt, key)
            app = web.Application(middlewares=[guard], client_max_size=30 * 1024 * 1024)
            app.add_routes(routes)
            self.runner = web.AppRunner(app, access_log=None)
            await self.runner.setup()
            await web.TCPSite(self.runner, "0.0.0.0", settings["port"], ssl_context=ctx).start()
            self.error = ""
        except OSError as e:
            self.error = (f"{settings['port']}번 포트를 쓸 수 없어요. 설정에서 다른 포트를 고르세요."
                          if getattr(e, "winerror", None) in (10048, 10013) else f"서버 시작 실패: {e}")
        except Exception as e:
            self.error = f"서버 시작 실패: {e}"
        if self.error and self.runner:  # 반쯤 뜬 서버 정리
            await self.runner.cleanup()
            self.runner = None

    def refresh_cert(self, names):
        """PC 주소(IP)가 바뀌면 인증서를 다시 만들어 바로 적용 (서버 재시작 없이)."""
        names = sorted(names)
        if not self.running() or names == getattr(self, "cert_for", None):
            return
        try:
            crt, key = ensure_cert(names)
            self.ssl_ctx.load_cert_chain(crt, key)  # 새 연결부터 새 인증서
            self.cert_for = names
        except Exception as e:
            note("오류", "", f"인증서 갱신 실패: {e}")

    async def _restart(self):
        if self.runner:
            await self.runner.cleanup()
            self.runner = None
        await self._start()

    def restart(self):
        asyncio.run_coroutine_threadsafe(self._restart(), self.loop).result(15)

    def run(self, coro, timeout=60):
        """다른 스레드(창)에서 코루틴 실행."""
        return asyncio.run_coroutine_threadsafe(coro, self.loop).result(timeout)

    def running(self):
        return self.runner is not None and not self.error
