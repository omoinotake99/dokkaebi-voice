"""음성 효과.

1.1.0 개선 (웹에서 찾은 방법 적용):
- 음높이·목소리 굵기(포먼트)·억양 폭을 따로 조절: Praat PSOLA 'Change gender' (parselmouth).
  예전 위상 보코더는 음높이만 바꿔서 '느리게 돌린 테이프'처럼 부자연스러웠음.
- 잔향을 대사용으로: 프리딜레이(40ms), 잔향에만 저음·고음 컷(250Hz~5kHz), 목소리가 나오는 동안 잔향을 줄이는
  더킹, 짧은 길이, 낮은 비율. 원음은 줄이지 않고 그대로 앞에 둠 → 메아리가 말소리를 덮지 않음.
- 속삭임: 짧은 프레임(21ms)으로 자음이 뭉개지지 않게, 원래 목소리를 조금 섞어 알아듣기 쉽게.
- 마무리: 목소리마다 크기를 RMS 기준으로 맞추고 부드럽게 리미트.

함수는 mono 배열을 받고, reverb/pan 뒤에는 stereo (N, 2).
"""
import numpy as np

RNG = np.random.default_rng()
N_FFT = 1024
HOP = 256


# ---------- 기본 도구 ----------
def _win(n):
    return np.hanning(n + 1)[:-1]


def stft(x, n=N_FFT, h=HOP):
    w = _win(n)
    x = np.pad(x, (n // 2, n // 2 + n))
    frames = 1 + (len(x) - n) // h
    idx = np.arange(n)[None, :] + h * np.arange(frames)[:, None]
    return np.fft.rfft(x[idx] * w, axis=1).T  # (bins, frames)


def istft(S, length, n=N_FFT, h=HOP):
    w = _win(n)
    frames = S.shape[1]
    fr = np.fft.irfft(S.T, n=n, axis=1) * w
    # 겹쳐 더하기를 (n/h)번의 큰 덧셈으로 (프레임마다 도는 파이썬 반복 없앰)
    r = n // h
    y = np.zeros(h * (frames + r - 1))
    ws = np.zeros_like(y)
    w2 = np.tile(w * w, (frames, 1))
    for k in range(r):
        y[k * h:k * h + frames * h] += fr[:, k * h:(k + 1) * h].reshape(-1)
        ws[k * h:k * h + frames * h] += w2[:, k * h:(k + 1) * h].reshape(-1)
    y = y / np.maximum(ws, 1e-3)
    y = y[n // 2:n // 2 + length]
    if len(y) < length:
        y = np.pad(y, (0, length - len(y)))
    return y


def resample_len(x, new_len):
    if new_len == len(x):
        return x
    return np.interp(np.linspace(0, len(x) - 1, new_len), np.arange(len(x)), x)


def resample_sr(x, sr, new_sr):
    if sr == new_sr:
        return x
    return resample_len(x, int(round(len(x) * new_sr / sr)))


def fftconv(a, b):
    n = len(a) + len(b) - 1
    nfft = 1 << (n - 1).bit_length()
    return np.fft.irfft(np.fft.rfft(a, nfft) * np.fft.rfft(b, nfft), nfft)[:n]


def _band_gain(f, lo=None, hi=None, order=4):
    g = np.ones_like(f)
    if lo:
        g *= 1 / np.sqrt(1 + (lo / np.maximum(f, 1e-3)) ** order)
    if hi:
        g *= 1 / np.sqrt(1 + (f / hi) ** order)
    return g


def band(x, sr, lo=None, hi=None):
    X = np.fft.rfft(x)
    return np.fft.irfft(X * _band_gain(np.fft.rfftfreq(len(x), 1 / sr), lo, hi), len(x))


def envelope(x, sr, win=0.06):
    """말소리 크기 곡선 (0~1)."""
    k = max(1, int(win * sr))
    e = np.convolve(np.abs(x), np.ones(k) / k, mode="same")
    return e / (np.max(e) + 1e-9)


def trim_silence(x, sr, thresh=0.01, keep=0.03):
    """앞뒤 무음 자르기 (문장 사이 쉼을 정확히 주려고)."""
    idx = np.where(np.abs(x) > thresh * (np.max(np.abs(x)) + 1e-9))[0]
    if not len(idx):
        return x
    k = int(keep * sr)
    return x[max(0, idx[0] - k):idx[-1] + k]


# ---------- 목소리 모양 ----------
def shape(x, sr, semitones=0.0, formant=1.0, intonation=1.0, duration=1.0):
    """Praat PSOLA: 음높이(반음)·굵기(포먼트 비율, <1 굵고 큼직)·억양 폭(0 단조~2 과장)·길이를 따로 조절."""
    if semitones == 0 and formant == 1 and intonation == 1 and duration == 1:
        return x
    import parselmouth
    from parselmouth.praat import call

    snd = parselmouth.Sound(np.asarray(x, dtype=np.float64), sampling_frequency=sr)
    try:
        med = call(snd.to_pitch(time_step=0.01, pitch_floor=60, pitch_ceiling=600), "Get quantile", 0, 0, 0.5, "Hertz")
    except Exception:
        med = float("nan")
    new_med = med * 2 ** (semitones / 12) if med == med and med > 0 else 0.0
    out = call(snd, "Change gender", 60, 600, float(formant), float(new_med), float(intonation), float(duration))
    y = out.values[0]
    if int(out.sampling_frequency) != int(sr):
        y = resample_sr(y, out.sampling_frequency, sr)
    return y


def pitch_curve(x, sr, semitones, portion=0.3, power=1.5):
    """끝부분 음높이를 점점 올리거나(+, 묻는 말) 내림(−, 단정). Praat 피치 티어를 고쳐 PSOLA 로 다시 합성."""
    if semitones == 0 or len(x) < sr * 0.2:
        return x
    import parselmouth
    from parselmouth.praat import call

    snd = parselmouth.Sound(np.asarray(x, dtype=np.float64), sampling_frequency=sr)
    dur = snd.duration
    start = dur * (1 - portion)
    m = call(snd, "To Manipulation", 0.01, 60, 600)
    tier = call(m, "Extract pitch tier")
    if call(tier, "Get number of points") == 0:  # 무성음(속삭임 등)은 그대로
        return x
    call(tier, "Formula", f"if x > {start} then self * 2^(({semitones}/12) * ((x-{start})/{dur - start})^{power}) else self fi")
    call([tier, m], "Replace pitch tier")
    out = call(m, "Get resynthesis (overlap-add)")
    y = out.values[0]
    return resample_sr(y, out.sampling_frequency, sr) if int(out.sampling_frequency) != int(sr) else y


def layer(x, sr, voices, duration=1.0):
    """여러 목소리 겹치기: voices = [(반음, 포먼트, 크기), ...]."""
    parts = [shape(x, sr, st, fm, 1.0, duration) * g for st, fm, g in voices]
    n = max(len(p) for p in parts)
    return sum(np.pad(p, (0, n - len(p))) for p in parts) / sum(g for _, _, g in voices)


def whisper(x, sr, voice_mix=0.12):
    """크기 스펙트럼은 두고 위상을 무작위로 → 성대 울림이 사라진 속삭임.
    프레임을 짧게(21ms) 해서 자음이 또렷하고, 원래 목소리를 조금 섞어 알아듣기 쉽게."""
    n, h = 512, 128
    S = stft(x, n, h)
    mag = np.abs(S)
    tilt = np.linspace(0.6, 1.5, mag.shape[0])[:, None]  # 고음 강조(숨소리)
    ph = RNG.uniform(-np.pi, np.pi, S.shape)
    w = istft(mag * tilt * np.exp(1j * ph), len(x), n, h)
    w = band(w, sr, lo=300)
    w /= np.max(np.abs(w)) + 1e-9
    v = x / (np.max(np.abs(x)) + 1e-9)
    return w * (1 - voice_mix) + v * voice_mix


def breath(x, sr, amount=0.35):
    """원래 목소리에 속삭임 그림자를 겹침 (유령)."""
    w = whisper(x, sr, 0.0)
    v = x / (np.max(np.abs(x)) + 1e-9)
    return v + w * amount


def eq(x, sr, hp=80, presence_db=0.0):
    """저음 웅웅거림 제거 + 2.5~4kHz 또렷함."""
    X = np.fft.rfft(x)
    f = np.fft.rfftfreq(len(x), 1 / sr)
    g = _band_gain(f, lo=hp, order=4) * (1 + (10 ** (presence_db / 20) - 1) * np.exp(-(((f - 3200) / 1400) ** 2)))
    return np.fft.irfft(X * g, len(x))


def drive(x, sr, amount):
    x = x / (np.max(np.abs(x)) + 1e-9)
    return np.tanh(amount * x) / np.tanh(amount)


def ringmod(x, sr, freq, mix):
    t = np.arange(len(x)) / sr
    return x * (1 - mix) + x * np.sin(2 * np.pi * freq * t) * mix


def tremolo(x, sr, rate, depth):
    t = np.arange(len(x)) / sr
    return x * (1 - depth * (0.5 + 0.5 * np.sin(2 * np.pi * rate * t)))



def reverb(x, sr, seconds, wet, predelay=0.04, duck=0.6):
    """mono → stereo. 원음은 그대로, 잔향은 뒤에서 (프리딜레이·대역 제한·더킹)."""
    n = int(seconds * sr)
    pd = int(predelay * sr)
    t = np.arange(n) / sr
    total = len(x) + pd + n - 1
    dry = np.pad(x, (0, total - len(x)))
    env = np.pad(envelope(x, sr, 0.08), (0, total - len(x)))
    duck_gain = 1 - duck * np.clip(env * 1.5, 0, 1)
    chans = []
    for _ in range(2):
        ir = RNG.standard_normal(n) * np.exp(-6.9 * t / seconds)
        ir = band(ir, sr, lo=250, hi=5000)
        ir /= np.sqrt(np.sum(ir ** 2)) + 1e-9
        ir = np.concatenate([np.zeros(pd), ir])
        w = fftconv(x, ir)[:total]
        chans.append(dry + w * duck_gain * wet)
    return np.stack(chans, axis=1)


def pan(st, sr, rate, width=0.35):
    """소리가 좌우로 천천히 떠다님 (가운데에서 너무 멀어지지 않게)."""
    t = np.arange(len(st)) / sr
    ang = (0.5 + width * np.sin(2 * np.pi * rate * t)) * np.pi / 2
    return np.stack([st[:, 0] * np.cos(ang), st[:, 1] * np.sin(ang)], axis=1) * 1.41


MONO_FX = {
    "shape": shape, "layer": layer, "whisper": whisper, "breath": breath, "eq": eq,
    "drive": drive, "ringmod": ringmod, "tremolo": tremolo,
}


def apply_chain(x, sr, chain):
    x = np.asarray(x, dtype=np.float64)
    st = None
    for op, *args in chain:
        if op in MONO_FX:
            if st is not None:
                raise ValueError(f"{op} 는 reverb/pan 앞에 와야 함")
            x = MONO_FX[op](x, sr, *args)
        elif op == "reverb":
            st = reverb(x, sr, *args)
        elif op == "pan":
            if st is None:
                st = np.stack([x, x], axis=1)
            st = pan(st, sr, *args)
        else:
            raise ValueError(op)
    if st is None:
        st = np.stack([x, x], axis=1)
    return st


def finalize(st, sr, volume=1.0, lead=0.3, target_rms=0.2):
    """목소리마다 크기를 RMS로 맞추고 부드럽게 리미트 + 앞쪽 무음."""
    st = np.asarray(st, dtype=np.float64)
    loud = np.abs(st).max(axis=1)
    active = st[loud > 0.05 * (loud.max() + 1e-9)]  # 말하는 부분만으로 크기 측정
    rms = np.sqrt(np.mean(active ** 2)) if len(active) else 1e-9
    st = st * (target_rms / (rms + 1e-9))
    st = np.tanh(st / 0.95) * 0.95  # 소프트 리미터
    st *= max(0.0, min(1.0, volume))
    fade = min(len(st), int(0.01 * sr))
    st[:fade] *= np.linspace(0, 1, fade)[:, None]
    st[-fade:] *= np.linspace(1, 0, fade)[:, None]
    st = np.concatenate([np.zeros((int(lead * sr), 2)), st])
    return st.astype(np.float32)


# ---------- 효과음 (합성) ----------
def _band_noise(n, sr, center, width):
    X = np.fft.rfft(RNG.standard_normal(n))
    f = np.fft.rfftfreq(n, 1 / sr)
    X *= np.exp(-(((f - center) / width) ** 2))
    y = np.fft.irfft(X, n)
    return y / (np.max(np.abs(y)) + 1e-9)


def sfx_knock(sr):
    out = np.zeros(int(2.2 * sr))
    for k, t0 in enumerate([0.0, 0.32, 0.64, 1.35]):
        n = int(0.18 * sr)
        tt = np.arange(n) / sr
        thump = np.sin(2 * np.pi * 95 * tt) * np.exp(-tt * 38)
        click = _band_noise(n, sr, 900, 500) * np.exp(-tt * 90) * 0.5
        s = int(t0 * sr)
        out[s:s + n] += (thump + click) * (0.7 if k == 3 else 1.0)
    return reverb(out, sr, 0.9, 0.35, predelay=0.01, duck=0.0)


def sfx_heartbeat(sr, beats=7):
    period = 0.95
    out = np.zeros(int((beats * period + 1) * sr))
    for b in range(beats):
        for off, amp in ((0.0, 1.0), (0.22, 0.75)):
            n = int(0.16 * sr)
            tt = np.arange(n) / sr
            s = int((b * period + off) * sr)
            out[s:s + n] += amp * np.sin(2 * np.pi * 52 * tt) * np.exp(-tt * 22) * np.sin(np.pi * tt / tt[-1]) ** 0.3
    return reverb(out, sr, 0.6, 0.2, predelay=0.01, duck=0.0)


def sfx_wind(sr, seconds=7.0):
    n = int(seconds * sr)
    t = np.arange(n) / sr
    wind = _band_noise(n, sr, 450, 300) * (0.55 + 0.45 * np.sin(2 * np.pi * 0.23 * t + 1.0))
    howl = _band_noise(n, sr, 1100, 120) * (0.5 + 0.5 * np.sin(2 * np.pi * 0.37 * t)) * 0.4
    drone = (np.sin(2 * np.pi * 55 * t) + np.sin(2 * np.pi * 55.7 * t)) * 0.25
    y = (wind + howl + drone) * np.sin(np.pi * t / seconds) ** 0.8
    return pan(reverb(y, sr, 2.5, 0.6, duck=0.0), sr, 0.1, 0.45)


SFX = {
    "knock": ("🚪 노크", sfx_knock),
    "heart": ("💓 심장소리", sfx_heartbeat),
    "wind": ("🌬️ 으스스 바람", sfx_wind),
}
