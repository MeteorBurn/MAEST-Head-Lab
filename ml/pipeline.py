"""Standalone frozen-backbone head, track-level evaluation and export. See ../AGENTS.md."""

import hashlib
import json
import re
from pathlib import Path

import numpy as np
import torch
from safetensors.torch import load_file, save_file
from sklearn.metrics import average_precision_score, f1_score

from .head import CustomHead, masked_loss, track_scores
from .native import FEATURE_STAGE


def valid_labels(labels):
    return (
        isinstance(labels, list)
        and bool(labels)
        and all(isinstance(s, str) and s == s.strip() and s for s in labels)
        and len({s.casefold() for s in labels}) == len(labels)
    )


def read_dataset(manifest):
    manifest = Path(manifest)
    obj = json.loads(manifest.read_text(encoding="utf8"))
    labels = obj["labels"]
    rows = []
    ids = set()
    if obj.get("feature_stage") != FEATURE_STAGE:
        raise ValueError("Incompatible feature stage")
    if not valid_labels(labels):
        raise ValueError("Invalid labels")
    for r in obj["tracks"]:
        if "id" in r:
            if r["id"] in ids:
                raise ValueError("Repeated track ID in dataset")
            ids.add(r["id"])
        split = r["split"]
        if split not in ("train", "validation", "test"):
            raise ValueError("Invalid split")
        x = np.load(manifest.parent / r["features"], allow_pickle=False)
        y = np.asarray(r["targets"])
        if (
            x.ndim != 2
            or x.shape[1] != 768
            or not len(x)
            or not np.isfinite(x).all()
            or y.shape != (len(labels),)
            or not np.isin(y, [-1, 0, 1]).all()
        ):
            raise ValueError("Invalid features/targets")
        rows.append((split, torch.tensor(x, dtype=torch.float32), torch.tensor(y)))
    if any(not any(r[0] == s for r in rows) for s in ("train", "validation", "test")):
        raise ValueError("All splits required")
    return obj, rows


@torch.no_grad()
def predict(head, rows, split):
    selected = [
        (track_scores(head, x).numpy(), y.numpy()) for s, x, y in rows if s == split
    ]
    return tuple(np.stack(v) for v in zip(*selected))


def threshold(pred, targets):
    mask = targets != -1
    if len(np.unique(targets[mask])) != 2:
        raise ValueError("Validation needs both classes per label")

    def quality(t):
        return f1_score(targets[mask], pred[mask] >= t, zero_division=0)

    return float(max(np.arange(1, 20) / 20, key=lambda t: (quality(t), -abs(t - 0.5))))


def evaluate(p, y, t):
    mask = y != -1
    return {
        "ap": float(average_precision_score(y[mask], p[mask]))
        if len(np.unique(y[mask])) == 2
        else None,
        "f1": float(f1_score(y[mask], p[mask] >= t, zero_division=0))
        if mask.any()
        else None,
    }


def baseline(rows, labels):
    """Independent logistic regressions on mean-pooled post-LN vectors. Same holdouts."""
    from sklearn.linear_model import LogisticRegression

    x = np.stack([f.mean(dim=0).numpy() for _, f, _ in rows])
    targets = np.stack([y.numpy() for _, _, y in rows])
    splits = np.asarray([s for s, _, _ in rows])
    result = {}
    for j, name in enumerate(labels):
        train = (splits == "train") & (targets[:, j] != -1)
        estimator = LogisticRegression(
            class_weight="balanced", max_iter=500, random_state=42
        ).fit(x[train], targets[train, j])
        scores = estimator.predict_proba(x)[:, 1]
        val = splits == "validation"
        test = splits == "test"
        t = threshold(scores[val], targets[val, j])
        result[name] = dict(evaluate(scores[test], targets[test, j], t), threshold=t)
    return result


def write_head(out, head, labels, sha, thresholds):
    out = Path(out)
    if (
        not valid_labels(labels)
        or len(labels) != head.out_features
        or len(thresholds) != len(labels)
        or not re.fullmatch("[a-f0-9]{64}", sha)
    ):
        raise ValueError("Invalid head configuration")
    out.mkdir(parents=True, exist_ok=False)
    weights = out / "custom-head.safetensors"
    save_file(head.state_dict(), str(weights))
    meta = {
        "labels": labels,
        "checkpoint_sha256": sha,
        "input_dim": 768,
        "normalization": "native_head_layernorm",
        "feature_stage": FEATURE_STAGE,
        "pooling": "sigmoid_then_mean",
        "thresholds": thresholds,
        "weights_sha256": hashlib.sha256(weights.read_bytes()).hexdigest(),
    }
    (out / "custom-head.json").write_text(
        json.dumps(meta, indent=2, allow_nan=False, ensure_ascii=False), encoding="utf8"
    )


def load_head(directory, checkpoint_sha256):
    directory = Path(directory)
    meta = json.loads((directory / "custom-head.json").read_text(encoding="utf8"))
    weights = directory / "custom-head.safetensors"
    labels = meta.get("labels")
    ts = meta.get("thresholds")
    if (
        not valid_labels(labels)
        or not isinstance(ts, list)
        or len(ts) != len(labels)
        or not all(type(t) in (int, float) and 0 <= t <= 1 for t in ts)
        or not re.fullmatch("[a-f0-9]{64}", checkpoint_sha256)
        or meta.get("checkpoint_sha256") != checkpoint_sha256
        or meta.get("weights_sha256")
        != hashlib.sha256(weights.read_bytes()).hexdigest()
        or meta.get("input_dim") != 768
        or meta.get("normalization") != "native_head_layernorm"
        or meta.get("feature_stage") != FEATURE_STAGE
        or meta.get("pooling") != "sigmoid_then_mean"
    ):
        raise ValueError("Incompatible head")
    head = CustomHead(len(labels))
    state = load_file(str(weights))
    if not all(
        v.dtype == torch.float32 and torch.isfinite(v).all() for v in state.values()
    ):
        raise ValueError("Invalid weights")
    head.load_state_dict(state, strict=True)
    return head.eval(), meta


def answer_weights(rows):
    """Give both answers of a genre equal total weight."""
    y = torch.stack([y for _, y in rows])
    counts = torch.stack([(y == value).sum(0) for value in (0, 1)]).float()
    return counts.sum(0) / (2 * counts.clamp(min=1))


def optimise(rows, classes, epochs, seed, after=lambda epoch, head: None):
    torch.manual_seed(seed)
    head = CustomHead(classes)
    opt = torch.optim.AdamW(head.parameters(), lr=0.001)
    weights = answer_weights(rows)
    for epoch in range(epochs):
        for i in torch.randperm(len(rows)).tolist():
            x, y = rows[i]
            opt.zero_grad()
            masked_loss(track_scores(head, x), y, weights).backward()
            opt.step()
        after(epoch, head)
    return head


def fit(manifest, output, epochs=30, seed=42, progress=lambda _: None):
    """Measure on held-out tracks, then fit the published head on every label."""
    obj, rows = read_dataset(manifest)
    if not 1 <= epochs <= 200 or not re.fullmatch(
        "[a-f0-9]{64}", obj["checkpoint_sha256"]
    ):
        raise ValueError("Invalid parameters")
    labels = obj["labels"]
    train = [(x, y) for s, x, y in rows if s == "train" and (y != -1).any()]
    val = [(x, y) for s, x, y in rows if s == "validation" and (y != -1).any()]
    for j in range(len(labels)):
        for part in (train, val):
            if not {0, 1}.issubset({int(y[j]) for _, y in part}):
                raise ValueError(
                    "Each label needs positive and negative training and validation examples"
                )
    history = []
    weights = answer_weights(train)

    @torch.no_grad()
    def record(epoch, head):
        progress(f"Проверочная модель · эпоха {epoch + 1} из {epochs}")
        history.append(
            {
                s: float(
                    torch.stack(
                        [
                            masked_loss(track_scores(head, x), y, weights)
                            for x, y in part
                        ]
                    ).mean()
                )
                for s, part in [("train", train), ("validation", val)]
            }
        )

    head = optimise(train, len(labels), epochs, seed, record)
    p, y = predict(head, rows, "validation")
    thresholds = [threshold(p[:, j], y[:, j]) for j in range(len(labels))]
    p, y = predict(head, rows, "test")
    metrics = {
        label: evaluate(p[:, j], y[:, j], thresholds[j])
        for j, label in enumerate(labels)
    }
    progress("Сравниваю с логистической регрессией")
    reference = baseline(rows, labels)
    # The report and thresholds describe the model above. Listening to candidates
    # checks this one, which has also seen the held-out answers.
    head = optimise(
        [(x, y) for _, x, y in rows if (y != -1).any()],
        len(labels),
        epochs,
        seed,
        lambda epoch, _: progress(f"Итоговая голова · эпоха {epoch + 1} из {epochs}"),
    )
    out = Path(output)
    write_head(out, head, labels, obj["checkpoint_sha256"], thresholds)
    for name, payload in [
        ("evaluation", metrics),
        ("history", history),
        ("baseline", reference),
    ]:
        (out / (name + ".json")).write_text(
            json.dumps(payload, indent=2, allow_nan=False, ensure_ascii=False),
            encoding="utf8",
        )
    return metrics


if __name__ == "__main__":
    import argparse

    p = argparse.ArgumentParser()
    p.add_argument("manifest")
    p.add_argument("output")
    p.add_argument("--epochs", type=int, default=30)
    a = p.parse_args()
    print(fit(a.manifest, a.output, a.epochs))
