"""목소리 복제용 모델 내려받기 (GitHub 파일 크기 제한 때문에 저장소에는 넣지 않음).

  python tools/download_models.py

- OpenVoice V2 음색 변환기 (MIT, MyShell.ai)  → models/openvoice_v2/converter/
- WavMark 워터마크 모델 (MIT)                   → models/wavmark/
"""
import os

from huggingface_hub import hf_hub_download

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FILES = [
    ("myshell-ai/OpenVoiceV2", "converter/config.json", "models/openvoice_v2"),
    ("myshell-ai/OpenVoiceV2", "converter/checkpoint.pth", "models/openvoice_v2"),
    ("M4869/WavMark", "step59000_snr39.99_pesq4.35_BERP_none0.30_mean1.81_std1.81.model.pkl", "models/wavmark"),
]


def main():
    for repo, name, dest in FILES:
        target = os.path.join(HERE, dest, name)
        if os.path.exists(target):
            print("있음:", target)
            continue
        path = hf_hub_download(repo_id=repo, filename=name, local_dir=os.path.join(HERE, dest))
        print("받음:", path)


if __name__ == "__main__":
    main()
