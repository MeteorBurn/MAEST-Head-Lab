"""MAEST integration. See ../AGENTS.md. No model downloads or training on import."""

import hashlib
from pathlib import Path

import torch
from torch import nn

from .head import track_scores

FEATURE_STAGE = "maest_head_layernorm_output_v1"


def native_parts(model):
    head = model.head
    if (
        not isinstance(head, nn.Sequential)
        or len(head) != 2
        or not isinstance(head[0], nn.LayerNorm)
        or not isinstance(head[1], nn.Linear)
        or head[1].in_features != 768
        or head[1].out_features != 519
        or tuple(head[0].normalized_shape) != (768,)
    ):
        raise ValueError("Expected original MAEST-519 LayerNorm + Linear head")
    if getattr(model, "distilled_type", None) != "mean" or len(model.labels) != 519:
        raise ValueError("Expected mean-distilled MAEST with 519 labels")
    return head[0], head[1]


@torch.no_grad()
def extract(model, waveform, check=lambda: None):
    check()
    norm, _ = native_parts(model)
    if model.training:
        raise ValueError("MAEST must be in eval mode")
    if waveform.ndim != 1 or not waveform.numel() or not torch.isfinite(waveform).all():
        raise ValueError("Expected finite mono 16 kHz waveform")
    # Upstream handles an entire mono track in one batch. Match its log-mel
    # and remainder policy exactly while bounding transformer memory per call.
    if getattr(model, "melspectrogram", None) is not None and hasattr(
        model, "img_size"
    ):
        spec = model.melspectrogram(waveform)
        b, t = model.img_size
        if spec.shape[0] != b:
            raise ValueError("Unexpected mel band count")
        frames = spec.shape[-1]
        if frames >= t:
            spec = spec[:, : frames // t * t].reshape(b, 1, -1, t).swapaxes(0, 2)
        else:
            spec = spec.reshape(1, 1, b, frames)
        chunks = []
        for part in spec.split(16 if spec.device.type == "cuda" else 2):
            check()
            chunks.append(model(part))
        logits, raw = (torch.cat(values, dim=0) for values in zip(*chunks))
    else:
        logits, raw = model(waveform)
    x = norm(raw)
    if (
        x.ndim != 2
        or x.shape[1] != 768
        or not len(x)
        or not torch.isfinite(x).all()
        or not torch.isfinite(logits).all()
        or logits.shape != (len(x), 519)
    ):
        raise ValueError("Unexpected MAEST output")
    return logits, x


@torch.no_grad()
def classify(model, waveform, custom):
    logits, x = extract(model, waveform)
    return logits.sigmoid().mean(0), track_scores(custom, x)


@torch.no_grad()
def merge(model, custom, labels):
    """Expand an already loaded model in memory; caller owns this instance."""
    norm, old = native_parts(model)
    labels = list(labels)
    if (
        not isinstance(custom, nn.Linear)
        or custom.in_features != 768
        or custom.out_features != len(labels)
        or not labels
        or len(set(labels)) != len(labels)
        or set(labels) & set(model.labels)
        or custom.bias is None
    ):
        raise ValueError("Invalid custom head or labels")
    new = nn.Linear(
        768, 519 + len(labels), device=old.weight.device, dtype=old.weight.dtype
    )
    new.weight.copy_(torch.cat((old.weight, custom.weight.to(old.weight))))
    new.bias.copy_(torch.cat((old.bias, custom.bias.to(old.bias))))
    model.head = nn.Sequential(norm, new).eval()
    model.labels = list(model.labels) + labels
    model.num_classes = len(model.labels)
    return model


def verified_checkpoint(path, expected):
    path = Path(path)
    with path.open("rb") as f:
        actual = hashlib.file_digest(f, "sha256").hexdigest()
    if actual != expected:
        raise ValueError("Checkpoint SHA256 mismatch")
    return path


@torch.no_grad()
def export_merged(model, custom, labels, destination):
    """Save a merged state dict; reload into an expanded verified base model."""
    from safetensors.torch import save_file

    merge(model, custom, labels)
    save_file(
        {
            k: v.detach().cpu().contiguous().clone()
            for k, v in model.state_dict().items()
        },
        str(destination),
    )


@torch.no_grad()
def restore_merged(model, labels, destination):
    from safetensors.torch import load_file

    merge(model, nn.Linear(768, len(labels)), labels)
    model.load_state_dict(load_file(str(destination)), strict=True)
    return model.eval()
