"""PC 소리 녹음 — 스피커로 나가는 소리를 그대로 녹음 (WASAPI 루프백, 발표자막과 같은 방식).

유튜브·영상 등에서 나오는 목소리를 바로 녹음해 '목소리 복제' 참고 음성으로 씁니다.
스피커가 조용할 때는 Windows 가 데이터를 보내지 않으므로 무음 구간은 자연히 빠집니다.
"""
import datetime
import os
import threading
import time

import numpy as np
import soundfile as sf

import core

RECORD_DIR = os.path.join(core.APP_DIR, "recordings")
MAX_SECONDS = 600  # 10분이면 자동으로 멈춤


def loopback_devices():
    try:
        import pyaudiowpatch as pa
        p = pa.PyAudio()
        try:
            return [d["name"] for d in p.get_loopback_device_info_generator()]
        finally:
            p.terminate()
    except Exception:
        return []


class LoopRecorder:
    def __init__(self):
        self._lock = threading.Lock()
        self._stop_lock = threading.Lock()  # 멈춤 버튼과 10분 자동 멈춤이 겹치지 않게
        self._pa = self._stream = None
        self._chunks = []
        self.rate = 48000
        self.ch = 2
        self.active = False
        self.started = 0.0
        self.level = 0.0
        self.samples = 0
        self.last = None  # 마지막 녹음 {"path", "seconds"}

    def start(self, device=""):
        import pyaudiowpatch as pa
        if self.active:
            return
        self._pa = pa.PyAudio()
        info = None
        if device:
            info = next((d for d in self._pa.get_loopback_device_info_generator() if d["name"] == device), None)
        try:
            info = info or self._pa.get_default_wasapi_loopback()
        except Exception:
            self._pa.terminate()
            raise core.Refused("녹음할 스피커를 찾지 못했어요. 스피커(또는 이어폰)가 연결돼 있는지 확인하세요.")
        self.rate = int(info["defaultSampleRate"])
        self.ch = max(1, int(info["maxInputChannels"]))
        self._chunks, self.samples, self.level = [], 0, 0.0
        self._stream = self._pa.open(format=pa.paInt16, channels=self.ch, rate=self.rate, input=True,
                                     input_device_index=info["index"], frames_per_buffer=self.rate // 20,
                                     stream_callback=self._callback, start=False)
        self.active, self.started = True, time.monotonic()
        self._stream.start_stream()
        threading.Thread(target=self._watch, name="rec-watch", daemon=True).start()

    def _callback(self, data, _frames, _time, _status):
        import pyaudiowpatch as pa
        a = np.frombuffer(data, dtype=np.int16).astype(np.float32) / 32768
        if self.ch > 1:
            a = a.reshape(-1, self.ch)[:, :2].mean(axis=1)  # 앞 두 채널(좌·우) 평균
        with self._lock:
            self._chunks.append(a)
            self.samples += len(a)
            self.level = float(min(1.0, np.sqrt(np.mean(a ** 2)) * 6))
        return (None, pa.paContinue)

    def _watch(self):
        while self.active:
            time.sleep(0.2)
            if time.monotonic() - self.started > MAX_SECONDS:
                try:
                    self.stop()
                except Exception:
                    pass
            elif self.active:
                self.level *= 0.6  # 소리가 끊기면 막대가 내려가게

    def stop(self):
        """녹음을 멈추고 wav 로 저장. 반환: {"path", "seconds"}."""
        with self._stop_lock:
            if not self.active:
                return self.last
            self.active = False
            try:
                self._stream.stop_stream()
                self._stream.close()
            finally:
                self._pa.terminate()
        with self._lock:
            x = np.concatenate(self._chunks) if self._chunks else np.zeros(0, np.float32)
            self._chunks = []
        if len(x) < self.rate * 1:
            self.last = None
            raise core.Refused("녹음된 소리가 거의 없어요. PC에서 소리가 나오는 동안 녹음해 주세요.")
        os.makedirs(RECORD_DIR, exist_ok=True)
        path = os.path.join(RECORD_DIR, f"PC녹음_{datetime.datetime.now():%Y%m%d_%H%M%S}.wav")
        sf.write(path, x, self.rate, subtype="PCM_16")
        self.last = {"path": path, "name": os.path.basename(path), "seconds": round(len(x) / self.rate, 1)}
        return self.last

    def status(self):
        return {"active": self.active, "elapsed": round(time.monotonic() - self.started, 1) if self.active else 0,
                "recorded": round(self.samples / self.rate, 1) if self.rate else 0,
                "level": round(self.level, 3), "last": self.last, "max": MAX_SECONDS}


recorder = LoopRecorder()


def play_file(path, volume=0.8):
    x, sr = sf.read(path, dtype="float32", always_2d=True)
    st = np.repeat(x[:, :1], 2, axis=1) if x.shape[1] == 1 else x[:, :2]
    core.player.add(core.fx.finalize(st, sr, volume, lead=0.1), sr)
