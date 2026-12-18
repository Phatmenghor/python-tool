"""Download and cache the optional offline Khmer TTS model for fallback dubbing."""
import os
import subprocess
import sys

MODEL = os.getenv("SHADOW_OFFLINE_KHMER_TTS_MODEL", "facebook/mms-tts-khm")


def main():
    try:
        import torch  # noqa: F401
        from transformers import AutoTokenizer, VitsModel
    except ImportError:
        print("Installing CPU-only PyTorch and transformers...", flush=True)
        subprocess.check_call([
            sys.executable, "-m", "pip", "install", "--no-cache-dir",
            "--index-url", "https://download.pytorch.org/whl/cpu", "torch==2.8.0",
        ])
        subprocess.check_call([sys.executable, "-m", "pip", "install", "--no-cache-dir", "transformers>=4.48,<5"])
        from transformers import AutoTokenizer, VitsModel

    try:
        AutoTokenizer.from_pretrained(MODEL, local_files_only=True)
        VitsModel.from_pretrained(MODEL, local_files_only=True)
    except OSError:
        pass
    else:
        print(f"Offline Khmer TTS model ready from cache: {MODEL}", flush=True)
        return

    print(f"Caching offline Khmer TTS model: {MODEL}", flush=True)
    AutoTokenizer.from_pretrained(MODEL)
    VitsModel.from_pretrained(MODEL)
    print(f"Offline Khmer TTS model ready: {MODEL}", flush=True)


if __name__ == "__main__":
    main()
