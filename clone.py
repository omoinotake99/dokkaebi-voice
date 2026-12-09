"""목소리 복제 — 참고 음성 파일의 음색으로 바꿔 말하기 (OpenVoice V2 음색 변환기, CPU).

동작: Edge 음성(또는 폰 녹음)으로 만든 말소리 → 음색만 참고 음성처럼 바꿈.
말 내용·억양·속도는 원래 소리를 따르고, 목소리 결(음색)만 바뀝니다.
결과물에는 들리지 않는 'AI 음성' 워터마크가 들어갑니다 (OpenVoice 기본 동작 유지).
"""
import datetime
import json
import os
import re
import threading
import uuid

import numpy as np
import soundfile as sf

import core
import fx

VOICE_DIR = os.path.join(core.APP_DIR, "voices")
INDEX = os.path.join(VOICE_DIR, "index.json")
MODEL_SR = 22050
WATERMARK = "step59000_snr39.99_pesq4.35_BERP_none0.30_mean1.81_std1.81.model.pkl"
# 바탕 Edge 음성의 음색을 재기 위한 문장 (한 번만 만들어 저장)
SRC_TEXT = ("오늘은 날씨가 정말 좋네요. 우리 같이 공원에 산책하러 갈까요? 저는 따뜻한 차를 마시면서 책을 읽는 걸 좋아해요. "
            "주말에는 가족들과 맛있는 음식을 먹으면서 이야기를 나누고, 저녁에는 영화를 한 편 보면서 쉬어요.")

_lock = threading.Lock()        # 변환은 한 번에 하나씩 (CPU를 다 씀)
_model_lock = threading.Lock()  # 미리 불러오기와 첫 요청이 동시에 모델을 두 번 올리지 않게
_tc = None
_src_cache = {}   # 바탕 Edge 음성 → 음색 벡터
_tgt_cache = {}   # 복제 목소리 id → 음색 벡터
_index = None     # index.json 내용 (저장할 때만 다시 씀)
os.makedirs(VOICE_DIR, exist_ok=True)


# ───────────────────────── 목록 ─────────────────────────
def voices():
    global _index
    if _index is None:
        try:
            with open(INDEX, encoding="utf-8") as f:
                _index = json.load(f)
        except (OSError, ValueError):
            _index = []
    return [dict(v) for v in _index]


def _save(lst):
    global _index
    tmp = INDEX + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(lst, f, ensure_ascii=False, indent=2)
    os.replace(tmp, INDEX)
    _index = [dict(v) for v in lst]


def get(vid):
    return next((v for v in voices() if v["id"] == vid), None)


def is_clone(voice):
    return isinstance(voice, str) and voice.startswith("clone:")


def clone_id(voice):
    return voice.split(":", 1)[1]


def voice_options():
    """설정 창의 목소리 선택 목록에 붙일 복제 목소리들."""
    return [(f"clone:{v['id']}", f"🧬 {v['name']}") for v in voices()]


# ───────────────────────── 모델 ─────────────────────────
def model():
    global _tc
    if _tc is not None:
        return _tc
    with _model_lock:
        if _tc is not None:
            return _tc
        import torch
        torch.set_num_threads(max(1, (os.cpu_count() or 4)))
        _shim_wavmark_deps()
        from openvoice.api import ToneColorConverter
        base = core.resource_path("models")
        tc = ToneColorConverter(os.path.join(base, "openvoice_v2", "converter", "config.json"), device="cpu",
                                watermark_path=os.path.join(base, "wavmark", WATERMARK))
        tc.load_ckpt(os.path.join(base, "openvoice_v2", "converter", "checkpoint.pth"))
        _tc = tc
        return _tc


def _shim_wavmark_deps():
    """wavmark 는 '파일 읽기' 기능 때문에 librosa·resampy 를 불러오지만, 워터마크 넣기에는 쓰지 않음.
    배포본에는 두 라이브러리를 넣지 않았으므로(무겁다) 빈 모듈로 대신함."""
    import importlib
    import sys
    import types
    for m in ("librosa", "resampy"):
        if m not in sys.modules:
            try:
                importlib.import_module(m)
            except ImportError:
                sys.modules[m] = types.ModuleType(m)


def preload():
    """복제 목소리가 있으면 미리 불러 둠 (첫 재생이 느리지 않게)."""
    def run():
        try:
            model()
        except Exception as e:
            core.note("오류", "", f"목소리 복제 준비 실패: {e}")
    if voices():
        threading.Thread(target=run, name="clone-preload", daemon=True).start()


def _to_model_sr(x, sr):
    import torch
    import torchaudio.functional as AF
    t = torch.as_tensor(np.asarray(x, dtype=np.float32))
    if sr != MODEL_SR:
        t = AF.resample(t, sr, MODEL_SR)
    peak = float(t.abs().max()) + 1e-9
    return t / max(1.0, peak)  # -1~1 안으로


def _se(x, sr):
    """화자 음색 벡터."""
    import torch
    from openvoice.mel_processing import spectrogram_torch
    tc = model()
    h = tc.hps.data
    y = _to_model_sr(x, sr).unsqueeze(0)
    spec = spectrogram_torch(y, h.filter_length, h.sampling_rate, h.hop_length, h.win_length, center=False)
    with torch.no_grad():
        return tc.model.ref_enc(spec.transpose(1, 2)).unsqueeze(-1)


def _se_long(x, sr, seg=8.0, max_segs=30):
    """긴 파일: 8초씩 잘라 말소리가 있는 구간만 골라 평균 (조용한 구간·잡음 제외)."""
    import torch
    n = int(seg * sr)
    pieces = [x[i:i + n] for i in range(0, max(1, len(x) - n // 2), n)] or [x]
    rms = np.array([np.sqrt(np.mean(p ** 2)) for p in pieces])
    keep = [p for p, r in zip(pieces, rms) if r >= 0.5 * np.median(rms) and len(p) > sr * 2] or pieces
    if len(keep) > max_segs:
        idx = np.linspace(0, len(keep) - 1, max_segs).astype(int)
        keep = [keep[i] for i in idx]
    with torch.no_grad():
        return torch.stack([_se(p, sr) for p in keep]).mean(0)


def _src_se(base_voice):
    """바탕 Edge 음성의 음색 (한 번 만들어 파일로 저장)."""
    import torch
    if base_voice in _src_cache:
        return _src_cache[base_voice]
    path = os.path.join(VOICE_DIR, f"_src_{re.sub(r'[^A-Za-z0-9-]', '_', base_voice)}.pt")
    if os.path.exists(path):
        se = torch.load(path)
    else:
        p = dict(core.preset_params("plain"))
        p["voice"] = base_voice
        x, sr = core.run_tts_plain(SRC_TEXT, p)
        se = _se_long(x, sr)
        torch.save(se, path)
    _src_cache[base_voice] = se
    return se


def _convert(x, sr, src_se, tgt_se, tau=0.3):
    import torch
    from openvoice.mel_processing import spectrogram_torch
    tc = model()
    h = tc.hps.data
    y = _to_model_sr(x, sr).unsqueeze(0)
    spec = spectrogram_torch(y, h.filter_length, h.sampling_rate, h.hop_length, h.win_length, center=False)
    with torch.no_grad():
        out = tc.model.voice_conversion(spec, torch.LongTensor([spec.size(-1)]), sid_src=src_se, sid_tgt=tgt_se, tau=tau)
    audio = out[0][0, 0].data.cpu().float().numpy()
    return fx.resample_sr(audio, MODEL_SR, sr), sr


def watermark(x, sr):
    """완성된 소리 전체에 들리지 않는 'AI 음성' 표시 (OpenVoice 기본 동작). 약 2.2초보다 짧으면 넣을 수 없음."""
    try:
        y = np.asarray(x, dtype=np.float32).copy()
        if len(y) >= 48000:
            with _lock:
                y = model().add_watermark(y, "dkbv")
        return y
    except Exception as e:
        core.note("오류", "", f"워터마크 실패: {e}")
        return x


# ───────────────────────── 쓰기 ─────────────────────────
def _tgt_se(vid):
    if vid not in _tgt_cache:
        import torch
        _tgt_cache[vid] = torch.load(os.path.join(VOICE_DIR, f"{vid}.pt"))
    return _tgt_cache[vid]


def convert_tts_chunk(x, sr, voice):
    """Edge 음성으로 만든 조각 → 복제 목소리."""
    v = get(clone_id(voice))
    if not v:
        return x
    with _lock:
        y, _ = _convert(x, sr, _src_se(v["base_voice"]), _tgt_se(v["id"]))
    return y


def convert_recording(x, sr, voice):
    """폰 녹음(엄마·아빠 목소리) → 복제 목소리. 원래 음색은 녹음 자체에서 잼."""
    v = get(clone_id(voice))
    if not v:
        return x
    with _lock:
        y, _ = _convert(x, sr, _se(x, sr), _tgt_se(v["id"]))
    return watermark(y, sr)


def base_voice_for(voice):
    v = get(clone_id(voice))
    return v["base_voice"] if v else "ko-KR-InJoonNeural"


def add(path, name):
    """참고 음성 파일 등록. 반환: 새 목소리 정보."""
    try:
        x, sr = sf.read(path, dtype="float32", always_2d=True)
    except Exception:
        raise core.Refused("이 파일은 읽을 수 없어요. wav · mp3 · flac · ogg 파일을 넣어 주세요.")
    x = x.mean(axis=1)
    sec = len(x) / sr
    if sec < 5:
        raise core.Refused("5초 이상인 음성이 필요해요 (10초~3분 권장).")
    x = x[: int(sr * 600)]  # 10분까지만 사용
    x = fx.band(x, sr, lo=70)
    import parselmouth
    import torch
    try:
        f0 = parselmouth.Sound(x[: int(sr * 120)].astype(np.float64), sampling_frequency=sr).to_pitch().selected_array["frequency"]
        f0 = float(np.median(f0[f0 > 0])) if np.any(f0 > 0) else 150.0
    except Exception:
        f0 = 150.0
    base = "ko-KR-SunHiNeural" if f0 >= 165 else "ko-KR-InJoonNeural"  # 바탕 목소리는 높낮이가 비슷한 쪽으로
    with _lock:
        se = _se_long(x, sr)
    vid = uuid.uuid4().hex[:8]
    torch.save(se, os.path.join(VOICE_DIR, f"{vid}.pt"))
    info = {"id": vid, "name": (name or os.path.splitext(os.path.basename(path))[0]).strip()[:30],
            "base_voice": base, "f0": round(f0), "seconds": round(min(sec, 600)),
            "created": datetime.datetime.now().strftime("%Y-%m-%d %H:%M")}
    lst = voices()
    lst.append(info)
    _save(lst)
    return info


def remove(vid):
    _save([v for v in voices() if v["id"] != vid])
    _tgt_cache.pop(vid, None)
    try:
        os.remove(os.path.join(VOICE_DIR, f"{vid}.pt"))
    except OSError:
        pass
    # 이 목소리를 쓰던 프리셋은 원래 목소리로
    for pid, ov in core.settings.get("presets", {}).items():
        if ov.get("voice") == f"clone:{vid}":
            ov["voice"] = core.BASE_PRESETS[pid]["voice"]
    core.save_settings()


def rename(vid, name):
    lst = voices()
    for v in lst:
        if v["id"] == vid and name.strip():
            v["name"] = name.strip()[:30]
    _save(lst)
