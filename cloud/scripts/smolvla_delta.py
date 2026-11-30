"""Ship a fine-tuned SmolVLA checkpoint over a slow link by sending only what the laptop can't rebuild.

`just finetune` freezes SmolVLA's vision-language backbone, and those weights are byte-identical to the
SmolVLM2 model (HuggingFaceTB/SmolVLM2-500M-Video-Instruct) that both machines already have in the
Hugging Face cache. `make` writes every other tensor (the trained action expert and projections,
~200 MB instead of ~900 MB) plus a checksum of every tensor; `apply` rebuilds the full
model.safetensors from the cached SmolVLM2 weights plus the delta and checks every tensor.

    # cloud: makes <ckpt>/../delta/ (small files + model_delta.safetensors + checksums.json)
    python smolvla_delta.py make outputs/train/pick_all_smolvla/checkpoints/005000/pretrained_model
    # laptop, after copying that delta/ folder: rebuilds a normal pretrained_model folder
    python smolvla_delta.py apply <delta dir> <output pretrained_model dir>

`apply` loads every model_delta*.safetensors in the delta folder.
"""

import hashlib
import json
import shutil
import sys
from pathlib import Path

import torch
from huggingface_hub import constants
from safetensors import safe_open
from safetensors.torch import load_file, save_file

VLM_REPO = "models--HuggingFaceTB--SmolVLM2-500M-Video-Instruct"
PREFIX = "model.vlm_with_expert.vlm."  # SmolVLA key = PREFIX + SmolVLM2 key


def vlm_tensors() -> dict[str, tuple]:
    """SmolVLM2 tensors by SmolVLA key, opened lazily (its onnx/ folder may be missing, so no snapshot_download)."""
    snaps = sorted((Path(constants.HF_HUB_CACHE) / VLM_REPO / "snapshots").glob("*"))
    out = {}
    for fn in snaps[-1].glob("*.safetensors"):
        f = safe_open(fn, "pt")
        out.update({PREFIX + k: (f, k) for k in f.keys()})
    return out


def digest(t: torch.Tensor) -> str:
    return hashlib.sha256(t.contiguous().view(torch.uint8).numpy().tobytes()).hexdigest()


def from_vlm(src: dict, key: str, like: torch.dtype) -> torch.Tensor | None:
    s = src.get(key)
    return s[0].get_tensor(s[1]).to(like) if s else None


def make(ckpt: Path) -> None:
    out = ckpt.parent / "delta"
    shutil.rmtree(out, ignore_errors=True)
    shutil.copytree(ckpt, out, ignore=shutil.ignore_patterns("model.safetensors"))
    src, full = vlm_tensors(), load_file(ckpt / "model.safetensors")
    keep = {}
    for k, v in full.items():
        b = from_vlm(src, k, v.dtype)
        if b is None or b.shape != v.shape or not torch.equal(b, v):
            keep[k] = v
    save_file(keep, out / "model_delta.safetensors")
    (out / "checksums.json").write_text(json.dumps(
        {k: {"sha256": digest(v), "dtype": str(v.dtype).removeprefix("torch.")} for k, v in full.items()}, indent=1))
    mb = sum(v.numel() * v.element_size() for v in keep.values()) / 1e6
    print(f"{out}: {len(keep)} of {len(full)} tensors to send, delta {mb:.0f} MB")


def apply(delta: Path, out: Path) -> None:
    sums = json.loads((delta / "checksums.json").read_text())
    sent = {}
    for fn in sorted(delta.glob("model_delta*.safetensors")):
        sent.update(load_file(fn))
    src, full, bad = vlm_tensors(), {}, []
    for k, s in sums.items():
        # older checksum files hold just the hash, without the dtype: try the usual ones
        sha, dtypes = (s["sha256"], [s["dtype"]]) if isinstance(s, dict) else (s, ["bfloat16", "float32", "float16"])
        cands = [sent[k]] if k in sent else [from_vlm(src, k, getattr(torch, d)) for d in dtypes]
        t = next((c for c in cands if c is not None and digest(c) == sha), None)
        if t is None:
            bad.append(k)
        full[k] = t
    if bad:
        raise SystemExit(f"{len(bad)} tensors missing or not matching the cloud checkpoint, e.g. {bad[:3]}")
    shutil.copytree(delta, out, ignore=shutil.ignore_patterns("model_delta*.safetensors", "checksums.json"),
                    dirs_exist_ok=True)
    save_file(full, out / "model.safetensors", metadata={"format": "pt"})
    print(f"{out}: rebuilt, all {len(full)} tensors match the cloud checkpoint")


if __name__ == "__main__":
    {"make": lambda: make(Path(sys.argv[2])), "apply": lambda: apply(Path(sys.argv[2]), Path(sys.argv[3]))}[sys.argv[1]]()
