"""Deterministic stratified splits. Unknown targets never count as negative."""

import json
from hashlib import sha256
from random import Random
from unicodedata import normalize

from .audio import KEY, cache_info, check_duration

SPLITS = ("train", "validation", "test")


def canonical(s):
    return " ".join(normalize("NFKC", s).casefold().split())


def fingerprint(state):
    obj = {k: state.get(k, {}) for k in ("genres", "annotations", "names")}
    return sha256(
        json.dumps(obj, sort_keys=True, ensure_ascii=False).encode()
    ).hexdigest()


def split_rows(state):
    """Hold out about 15% of every answer of every genre for thresholds and for the test."""
    labels = state["genres"]
    if not labels:
        raise ValueError("Добавьте хотя бы один жанр.")
    targets = {}
    for key, ann in sorted(state["annotations"].items()):
        row = [{"yes": 1, "no": 0}.get(ann.get(g), -1) for g in labels]
        if max(row) < 0:
            continue
        if not KEY.fullmatch(key) or key not in state.get("names", {}):
            raise ValueError("У размеченного трека нет соответствующего аудиофайла.")
        targets[key] = row
    if not targets:
        raise ValueError("Разметьте треки. Нужны ответы «Да» и «Нет».")
    keys = list(targets)
    Random(42).shuffle(keys)
    cells = []
    for j, genre in enumerate(labels):
        for value, answer in ((1, "Да"), (0, "Нет")):
            cell = [k for k in keys if targets[k][j] == value]
            if len(cell) < 3:
                raise ValueError(
                    f"«{genre}» · ответов «{answer}» — {len(cell)}. Нужно минимум три."
                )
            cells.append(cell)
    # Place the rarest answers first, so common ones cannot use up their tracks.
    split = {}
    for cell in sorted(cells, key=len):
        hold = max(1, round(len(cell) * 0.15))
        need = {"validation": hold, "test": hold, "train": len(cell) - 2 * hold}
        for key in cell:
            if key in split:
                need[split[key]] -= 1
        for key in cell:
            if key not in split:
                split[key] = max(need, key=need.get)
                need[split[key]] -= 1
    for cell in cells:
        if {split[k] for k in cell} != set(SPLITS):
            raise ValueError(
                "Не удалось разделить треки так, чтобы для каждого жанра были «Да» и «Нет» во всех трёх выборках. Добавьте примеры."
            )
    return [
        {"id": k, "targets": targets[k], "split": name}
        for name in SPLITS
        for k in keys
        if split[k] == name
    ]


def readiness(state, root):
    try:
        rows = split_rows(state)
        for r in rows:
            key = r["id"]
            name = state["names"][key]
            try:
                check_duration(cache_info(root, key)["duration"])
            except OSError as exc:
                raise ValueError(
                    f"Файл недоступен. Повторите импорт «{name}»."
                ) from exc
            except ValueError as exc:
                raise ValueError(f"«{name}» · {exc}") from exc
        return {
            "ready": True,
            "counts": {s: sum(r["split"] == s for r in rows) for s in SPLITS},
            "total": len(rows),
        }
    except ValueError as e:
        return {"ready": False, "message": str(e)}
