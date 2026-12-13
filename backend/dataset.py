"""Deterministic whole-group splits. Unknown targets never count as negative."""

import json
from collections import defaultdict
from hashlib import sha256
from random import Random
from unicodedata import normalize

from .audio import KEY, cache_info, check_duration

SPLITS = ("train", "validation", "test")


def canonical(s):
    return " ".join(normalize("NFKC", s).casefold().split())


def positive_groups(state):
    groups = {g: set() for g in state["genres"]}
    for key, answers in state["annotations"].items():
        group = canonical(state.get("groups", {}).get(key, ""))
        if group:
            for genre, answer in answers.items():
                if answer == "yes" and genre in groups:
                    groups[genre].add(group)
    return {g: len(keys) for g, keys in groups.items()}


def fingerprint(state):
    obj = {k: state.get(k, {}) for k in ("genres", "annotations", "groups", "names")}
    return sha256(
        json.dumps(obj, sort_keys=True, ensure_ascii=False).encode()
    ).hexdigest()


def split_rows(state):
    labels = state["genres"]
    if not labels:
        raise ValueError("Добавьте хотя бы один жанр.")
    buckets = defaultdict(list)
    coverage = [[set(), set()] for _ in labels]
    for key, ann in sorted(state["annotations"].items()):
        targets = [{"yes": 1, "no": 0}.get(ann.get(g), -1) for g in labels]
        if max(targets) < 0:
            continue
        if not KEY.fullmatch(key) or key not in state.get("names", {}):
            raise ValueError("У размеченного трека нет соответствующего аудиофайла.")
        group = canonical(state.get("groups", {}).get(key, ""))
        if not group:
            raise ValueError(
                "Укажите артиста или группу для трека «" + state["names"][key] + "»."
            )
        buckets[group].append({"id": key, "group": group, "targets": targets})
        for j, target in enumerate(targets):
            if target != -1:
                coverage[j][target].add(group)
    if not buckets:
        raise ValueError("Разметьте треки и укажите группы по артисту или релизу.")
    for genre, sets in zip(labels, coverage):
        for ans, groups in zip(["Нет", "Да"], sets):
            if len(groups) < 3:
                raise ValueError(
                    f"«{genre}» · ответ «{ans}» есть в {len(groups)} группах. Нужно минимум три независимые группы для такого ответа."
                )
    # Search only by label coverage, never by scores. Try larger holdouts for small sets.
    groups = sorted(buckets)
    rng = Random(42)
    masks = {}
    for group, rows in buckets.items():
        mask = 0
        for r in rows:
            for j, v in enumerate(r["targets"]):
                if v != -1:
                    mask |= 1 << (2 * j + v)
        masks[group] = mask
    full = (1 << (2 * len(labels))) - 1

    def covers(keys):
        m = 0
        for k in keys:
            m |= masks[k]
            if m == full:
                return True
        return False

    for n in sorted({max(1, int(len(groups) * p)) for p in (0.15, 0.20, 0.25, 1 / 3)}):
        for _ in range(max(10, min(400, 200000 // len(groups)))):
            rng.shuffle(groups)
            parts = (groups[2 * n :], groups[n : n * 2], groups[:n])
            if all(covers(part) for part in reversed(parts)):
                return [
                    dict(row, split=s)
                    for s, part in zip(SPLITS, parts)
                    for key in part
                    for row in buckets[key]
                ]
    raise ValueError(
        "Не удалось разделить группы так, чтобы для каждого жанра были «Да» и «Нет» во всех трёх выборках. Добавьте независимые примеры."
    )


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
            "groups": len({r["group"] for r in rows}),
            "total": len(rows),
        }
    except ValueError as e:
        return {"ready": False, "message": str(e)}
