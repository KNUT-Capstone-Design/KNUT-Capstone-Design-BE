"""Fail before building/running if Git LFS weights are missing or corrupted."""
import hashlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MODELS = {
    'ai/best_detector_model.pth': 'fd4b790cc1d2d6a247e754c35db0d2461eaa2e9b5fd341ad2cab6d43d1cd50a7',
    'ai/kcelectra_bigdata_model/model.safetensors': 'be4fb80548f0e94242a860748e3b138982f7bc876f1a0402fd79477ecdd244d7',
    'ai/qr_url_model.pkl': '4c3db43366c21ec510c1e49ae10c99c2e9a804f4c073d9a9ace0dafdec9b09fa',
}


def main():
    for name, expected in MODELS.items():
        path = ROOT / name
        if not path.is_file():
            raise SystemExit(f"Missing model: {name}. Run git lfs pull.")
        digest = hashlib.sha256()
        with path.open("rb") as model:
            for chunk in iter(lambda: model.read(1024 * 1024), b""):
                digest.update(chunk)
        if digest.hexdigest() != expected:
            raise SystemExit(f"Invalid model or LFS pointer: {name}. Run git lfs pull and git lfs fsck.")
        print(f"Model verified: {name}")


if __name__ == "__main__":
    main()
