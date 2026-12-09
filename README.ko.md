[English](README.md) | 한국어

# 👹 도깨비 목소리 (Dokkaebi Voice)

폰이나 PC에서 글을 쓰거나 말하면, **집 PC 스피커에서 무서운 목소리로** 나오게 하는 Windows 프로그램입니다.
“양치 안 하면… 도깨비가 찾아간다…” 같은 말로 아이들이 엄마·아빠 말을 잘 듣도록 돕는 **가정용 훈육 도우미**입니다.

## 할 수 있는 것
- **목소리 6종**: 👹 괴물 · 🤫 속삭임(좌우로 움직임) · 👻 유령 · 😈 악마 · 🧚 요정(칭찬용) · 🔈 기본. 음높이·굵기·억양·말 속도·쉼·울림 조절
- **문장부호 감정 표현**: `!` 세게 · `?` 끝을 올려 묻듯이 · `,` 잠깐 쉬고 · `…` 여운 · `.` 단호하게
- **보내는 방법 두 가지**
  - 🏠 **브라우저**: 같은 와이파이에서 QR 코드로 접속, 앱 설치 없음 (아이폰·안드로이드·PC)
  - 📲 **텔레그램**: 어디서나(LTE·5G). 텔레그램 봇으로 글자·🎤 음성 메시지·버튼
- **내 목소리 변조**: 폰으로 말하면 변조해서 재생
- **🧬 목소리 복제**: 음성 파일이나 PC 소리 녹음으로 그 목소리로 말하게 함 (CPU만으로 동작, OpenVoice V2)
- 자주 쓰는 말 버튼, 효과음(노크·심장소리·바람), 최대 볼륨 제한, 받기 일시정지, 알림 영역에서 백그라운드 실행, Windows 시작 시 자동 실행

## 설치 (사용자)
1. [Releases](../../releases) 에서 `DokkaebiVoice_<버전>.zip` 을 받아 압축을 풉니다.
2. **`설치.bat`** 을 실행하면 바탕화면에 **도깨비 목소리**가 생기고 프로그램이 켜집니다 (관리자 권한 필요 없음).
3. 처음 실행할 때 **“Windows의 PC 보호”** 창이 뜨면 **추가 정보 → 실행**을 누르세요 (코드 서명이 없는 프로그램이라 나오는 안내입니다).
4. 방화벽 창이 뜨면 **허용**. 자세한 사용법은 프로그램의 **📱 폰 연결** 메뉴와 [`사용법.md`](사용법.md) 에 있습니다.

요구 사항: Windows 10/11 (64비트), Edge WebView2 런타임(Windows 11 기본 포함), 글자→음성에 인터넷 연결

## 직접 빌드 (개발자)
```bat
python -m pip install torch torchaudio --index-url https://download.pytorch.org/whl/cpu
python -m pip install -r requirements.txt
python tools\download_models.py   :: 목소리 복제 모델 (Hugging Face)
python app.py                     :: 바로 실행
python build.py                   :: dist\DokkaebiVoice\ 와 배포 zip 만들기
```
Python 3.12 에서 만들었습니다.

| 파일 | 내용 |
|---|---|
| `app.py` | 설정 창(pywebview) · 알림 영역 · 자동 실행 · 자체 점검(`--selftest`) |
| `core.py` | 설정 · 목소리 만들기(edge-tts + 감정 표현) · 재생 · 폰 접속 HTTPS 서버 |
| `fx.py` | 효과(Praat PSOLA, 속삭임, 잔향 등) · 효과음 합성 |
| `clone.py` | 목소리 복제 (OpenVoice V2 음색 변환기) |
| `recorder.py` | PC 소리 녹음 (WASAPI 루프백) |
| `telegram_bot.py` | 텔레그램 봇 (롱 폴링, 토큰은 DPAPI 암호화) |
| `ui/app.html` · `static/index.html` | PC 설정 창 · 폰 화면 |
| `installer/` | 설치·제거 스크립트 |

## 올바른 사용
- 아이를 **겁주기보다 돕기** 위한 도구입니다. 무서운 목소리는 짧게, 잘했을 때는 🧚 요정 목소리로 칭찬해 주세요. 최대 볼륨 설정으로 아이 귀를 보호하세요.
- **목소리 복제**는 본인이나 동의한 가족 목소리로 집에서 개인적으로만 쓰세요. 다른 사람의 목소리를 흉내 낸 소리를 그 사람인 것처럼 공유하면 음성권·퍼블리시티권 침해가 될 수 있습니다. 결과물에는 들리지 않는 AI 음성 워터마크가 들어갑니다.
- 글자→음성은 Microsoft Edge 의 ‘소리 내어 읽기’ 서비스(비공식)를 쓰므로 언제든 바뀌거나 막힐 수 있습니다.

## 라이선스
**GNU GPL v3** — [`LICENSE`](LICENSE). 외부 구성 요소는 [`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md) 를 보세요.
`openvoice/` 폴더는 [OpenVoice](https://github.com/myshell-ai/OpenVoice) (MIT, © 2024 MyShell.ai) 의 음색 변환기 부분을 일부 수정해 포함한 것입니다.
