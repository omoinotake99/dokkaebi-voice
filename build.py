r"""실행 파일(.exe)과 배포 압축 파일 만들기.

  python build.py

결과:
  dist\DokkaebiVoice\DokkaebiVoice.exe   (폴더째 쓰는 형태)
  dist\도깨비목소리_<버전>.zip            (설치.bat · 제거.bat 포함, 다른 PC에 나눠 줄 파일)
받는 사람은 압축을 풀고 설치.bat 을 실행합니다. Python 설치 필요 없음.
(Windows 10/11, Edge WebView2 런타임 필요 — Windows 11은 기본 포함)
"""
import os
import shutil
import subprocess
import sys
import zipfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from core import VERSION  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
ICON = os.path.join(HERE, "assets", "icon.ico")
NAME = "DokkaebiVoice"


def make_icon():
    """보라색 둥근 사각형 + 하얀 유령."""
    from PIL import Image, ImageDraw

    os.makedirs(os.path.dirname(ICON), exist_ok=True)
    S = 256
    img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle((8, 8, S - 8, S - 8), radius=56, fill=(70, 30, 110, 255))
    # 유령 몸통: 위는 반원, 아래는 물결
    d.ellipse((58, 40, 198, 180), fill=(255, 255, 255, 255))
    d.rectangle((58, 110, 198, 200), fill=(255, 255, 255, 255))
    for i in range(4):
        x = 58 + i * 35
        d.ellipse((x, 182, x + 35, 218), fill=(255, 255, 255, 255) if i % 2 == 0 else (70, 30, 110, 255))
    # 눈과 입
    d.ellipse((92, 92, 118, 126), fill=(40, 16, 64, 255))
    d.ellipse((138, 92, 164, 126), fill=(40, 16, 64, 255))
    d.ellipse((114, 140, 142, 170), fill=(40, 16, 64, 255))
    img.save(ICON, sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])


def write_version_file():
    v = tuple(int(x) for x in VERSION.split(".")) + (0,)
    path = os.path.join(HERE, "build", "version.txt")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(f"""VSVersionInfo(
  ffi=FixedFileInfo(filevers={v}, prodvers={v}, mask=0x3f, flags=0x0, OS=0x40004, fileType=0x1, subtype=0x0, date=(0, 0)),
  kids=[StringFileInfo([StringTable('041204B0', [
    StringStruct('FileDescription', '도깨비 목소리'),
    StringStruct('ProductName', '도깨비 목소리'),
    StringStruct('FileVersion', '{VERSION}'),
    StringStruct('ProductVersion', '{VERSION}'),
    StringStruct('OriginalFilename', '{NAME}.exe')])]),
    VarFileInfo([VarStruct('Translation', [0x0412, 1200])])])
""")
    return path


KEEP_PORTAUDIO = "libportaudio64bit.dll"
DROP_META = {"RECORD", "WHEEL", "INSTALLER", "REQUESTED"}  # 라이선스 파일은 남김 (배포 시 함께 넣어야 함)


def prune(root):
    """쓰지 않는 파일 정리. webview/lib 의 x86·arm64 파일은 지우면 창이 안 열림(발표자막 2.0.0 경험) — 그대로 둠."""
    before = sum(len(f) for _, _, f in os.walk(root))
    pa = os.path.join(root, "_sounddevice_data", "portaudio-binaries")
    if os.path.isdir(pa):
        for f in os.listdir(pa):
            if f != KEEP_PORTAUDIO:
                os.remove(os.path.join(pa, f))
    for rel in ("torch/include", "torch/share", "torch/test", "torch/testing/_internal/data"):
        shutil.rmtree(os.path.join(root, rel), ignore_errors=True)
    tl = os.path.join(root, "torch", "lib")
    if os.path.isdir(tl):  # 빌드용 정적 라이브러리(.lib) — 실행에는 필요 없음
        for f in os.listdir(tl):
            if f.endswith(".lib"):
                os.remove(os.path.join(tl, f))
    for rel in ("webview/lib/pywebview-android.jar", "pythonnet/runtime/Python.Runtime.xml"):
        p = os.path.join(root, rel)
        if os.path.exists(p):
            os.remove(p)
    for folder, _dirs, files in os.walk(root, topdown=False):
        if ".dist-info" in folder:
            for f in files:
                if f in DROP_META:
                    os.remove(os.path.join(folder, f))
            if not os.listdir(folder):
                os.rmdir(folder)
    after = sum(len(f) for _, _, f in os.walk(root))
    print(f"정리: 파일 {before} → {after}")


def main():
    sys.path.insert(0, os.path.join(HERE, "tools"))
    import download_models
    download_models.main()  # 목소리 복제 모델이 없으면 받기
    make_icon()
    sep = ";"
    args = [
        sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean", "--windowed",
        "--name", NAME, "--icon", ICON, "--specpath", os.path.join(HERE, "build"),
        "--add-data", f"{os.path.join(HERE, 'ui')}{sep}ui",
        "--add-data", f"{os.path.join(HERE, 'static')}{sep}static",
        "--add-data", f"{ICON}{sep}assets",
        "--add-data", f"{os.path.join(HERE, 'models')}{sep}models",   # 목소리 복제 모델 (OpenVoice V2 변환기 · wavmark)
        "--hidden-import", "clone",
        "--hidden-import", "recorder",
        "--collect-binaries", "pyaudiowpatch",
        "--hidden-import", "torchaudio.functional",
        "--exclude-module", "librosa",      # OpenVoice 변환기만 쓰므로 불필요 (numba 등 무거움)
        "--exclude-module", "numba",
        "--exclude-module", "llvmlite",
        "--exclude-module", "torch.utils.tensorboard",
        "--exclude-module", "matplotlib",
        "--exclude-module", "scipy",
        "--exclude-module", "resampy",
        "--exclude-module", "sklearn",
        "--exclude-module", "pandas",
        "--collect-data", "webview",
        "--collect-binaries", "webview",
        "--hidden-import", "pystray._win32",
        "--hidden-import", "qrcode.image.svg",
        "--hidden-import", "parselmouth",
        "--exclude-module", "tkinter",
        "--exclude-module", "setuptools",
        "--exclude-module", "pkg_resources",
        "--version-file", write_version_file(),
        os.path.join(HERE, "app.py"),
    ]
    subprocess.run(args, check=True, cwd=HERE)
    out = os.path.join(HERE, "dist", NAME)
    prune(os.path.join(out, "_internal"))
    shutil.copy(os.path.join(HERE, "사용법.md"), os.path.join(out, "사용법.md"))
    for name in ("LICENSE", "THIRD_PARTY_NOTICES.md"):
        shutil.copy(os.path.join(HERE, name), os.path.join(out, name))

    top = f"도깨비목소리_{VERSION}"
    zpath = os.path.join(HERE, "dist", f"{NAME}_{VERSION}.zip")  # 파일 이름은 영문 (GitHub 가 한글을 지움)
    with zipfile.ZipFile(zpath, "w", zipfile.ZIP_DEFLATED) as z:
        for name in ("설치.bat", "제거.bat", "install.ps1", "uninstall.ps1"):
            z.write(os.path.join(HERE, "installer", name), f"{top}/{name}")
        z.write(os.path.join(HERE, "사용법.md"), f"{top}/사용법.md")
        for name in ("LICENSE", "THIRD_PARTY_NOTICES.md"):  # GPLv3 · 외부 라이브러리 라이선스
            z.write(os.path.join(HERE, name), f"{top}/{name}")
        for folder, _dirs, files in os.walk(out):
            for f in files:
                full = os.path.join(folder, f)
                z.write(full, f"{top}/{NAME}/" + os.path.relpath(full, out).replace(os.sep, "/"))
    print("완료:", zpath, f"{os.path.getsize(zpath) / 1e6:.0f} MB")


if __name__ == "__main__":
    main()
