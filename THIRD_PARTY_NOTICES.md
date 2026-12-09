# 외부 구성 요소와 라이선스

도깨비 목소리는 **GNU GPL v3** 로 배포됩니다 (`LICENSE`). Praat(parselmouth)가 GPLv3 이므로 전체 프로그램도 GPLv3 를 따릅니다.
아래 구성 요소를 함께 씁니다. 배포본(`DokkaebiVoice\_internal\*.dist-info\`)에 각 라이선스 원문이 들어 있습니다.

| 구성 요소 | 용도 | 라이선스 |
|---|---|---|
| [OpenVoice V2](https://github.com/myshell-ai/OpenVoice) (MyShell.ai) — `openvoice/` 일부 수정 포함, 모델 가중치 | 목소리 복제(음색 변환) | MIT |
| [WavMark](https://github.com/wavmark/wavmark) — 모델 가중치 | AI 음성 워터마크 | MIT |
| [Praat](https://www.fon.hum.uva.nl/praat/) / [Parselmouth](https://github.com/YannickJadoul/Parselmouth) | 음높이·굵기·억양 조절 (PSOLA) | GPL-3.0-or-later |
| [edge-tts](https://github.com/rany2/edge-tts) | 글자 → 음성 (Microsoft Edge 소리 내어 읽기 서비스) | LGPL-3.0 / MIT |
| [pystray](https://github.com/moses-palmer/pystray) | 알림 영역 아이콘 | LGPL-3.0 |
| [PyTorch](https://pytorch.org/), torchaudio | 목소리 복제 계산 | BSD-3-Clause 계열 |
| [pywebview](https://pywebview.flowrl.com/) | 설정 창 | BSD-3-Clause |
| [aiohttp](https://github.com/aio-libs/aiohttp) | 폰 접속 서버 · 텔레그램 | Apache-2.0 |
| [NumPy](https://numpy.org/) | 소리 계산 | BSD-3-Clause |
| [python-sounddevice](https://github.com/spatialaudio/python-sounddevice) / PortAudio | 재생 | MIT |
| [python-soundfile](https://github.com/bastibe/python-soundfile) / libsndfile | 소리 파일 읽기·쓰기 | BSD-3-Clause / LGPL-2.1 |
| [PyAudioWPatch](https://github.com/s0d3s/PyAudioWPatch) | PC 소리 녹음 (WASAPI 루프백) | Apache-2.0 |
| [cryptography](https://github.com/pyca/cryptography) | 폰 접속용 인증서 | Apache-2.0 / BSD |
| [qrcode](https://github.com/lincolnloop/python-qrcode) | QR 코드 | BSD |
| [Pillow](https://python-pillow.org/) | 아이콘 | MIT-CMU |
| [huggingface_hub](https://github.com/huggingface/huggingface_hub) | (wavmark 의존성) | Apache-2.0 |
| [PyInstaller](https://pyinstaller.org/) | 실행 파일 만들기 | GPL-2.0 (배포물 예외 조항) |

## 참고
- **Edge 음성(edge-tts)** 은 Microsoft 의 공식 공개 API 가 아니라 Edge 브라우저의 ‘소리 내어 읽기’ 서비스를 이용합니다. 예고 없이 바뀌거나 막힐 수 있고, 상업적 이용에는 적합하지 않습니다.
- **목소리 복제** 결과물에는 들리지 않는 AI 음성 워터마크(WavMark)가 들어갑니다.
