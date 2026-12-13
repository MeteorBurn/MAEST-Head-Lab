"""Offline integration test against the launcher. No model fitting, no user files."""

import argparse
import contextlib
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import urllib.request
import zipfile
from pathlib import Path

import numpy as np
import soundfile as sf
from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from backend.config import SHA
from backend.dataset import fingerprint


def fixture(root, state):
    """A fixed pair of linear outputs with illustrative test metrics, never published."""
    import torch

    from ml.head import CustomHead
    from ml.pipeline import write_head

    ident = "b" * 32
    run = root / "runs" / ident
    folder = run / "head"
    layer = CustomHead(2)
    with torch.no_grad():
        layer.bias.zero_()
        layer.weight.zero_()
    labels = state["genres"]
    write_head(folder, layer, labels, SHA, [0.3, 0.7])
    metrics = {k: {"f1": 0.5, "ap": 0.4} for k in labels}
    for f, o in [
        ("evaluation", metrics),
        (
            "history",
            [{"train": 0.8, "validation": 0.9}, {"train": 0.5, "validation": 0.6}],
        ),
        ("baseline", {k: dict(v, threshold=0.5) for k, v in metrics.items()}),
    ]:
        (folder / (f + ".json")).write_text(json.dumps(o), encoding="utf8")
    meta = {
        "id": ident,
        "labels": labels,
        "thresholds": [0.3, 0.7],
        "device": "cpu",
        "epochs": 2,
        "created": "2024-01-01T00:00:00+00:00",
        "counts": {"train": 2, "validation": 2, "test": 2},
        "source": fingerprint(state),
    }
    (run / "run.json").write_text(json.dumps(meta), encoding="utf8")


@contextlib.contextmanager
def launched(root, checkpoint):
    env = dict(
        os.environ,
        HEADLAB_DB=str(root / "lab.sqlite"),
        HEADLAB_MODEL=str(checkpoint or root / "none.ckpt"),
        PYTHONIOENCODING="utf-8",
    )
    with (root / "server.log").open("w", encoding="utf8") as log:
        proc = subprocess.Popen(
            [sys.executable, "-B", "-u", "lab.py", "--no-browser"],
            cwd=ROOT,
            env=env,
            stdout=log,
            stderr=subprocess.STDOUT,
        )
        try:
            for _ in range(200):
                output = (root / "server.log").read_text("utf8")
                address = re.search(r"http://127\.0\.0\.1:\d+", output)
                if address:
                    try:
                        with urllib.request.urlopen(
                            address[0] + "/api/status", timeout=2
                        ) as r:
                            if r.status == 200:
                                break
                    except OSError:
                        pass
                time.sleep(0.1)
            else:
                raise RuntimeError(output)
            yield address[0]
        finally:
            proc.terminate()
            proc.wait(timeout=12)


def verify(page, root, checkpoint):
    def button(code):
        return page.locator(f'[data-act="{code}"]:visible').first

    def click(code):
        button(code).click()

    def saved():
        expect(page.locator("#phase")).to_have_text("Сохранено")
        expect(page.locator("#failure")).to_be_hidden()

    def choose_audio(selector):
        with page.expect_file_chooser() as opened:
            page.locator(selector).click()
        chooser = opened.value
        assert chooser.element.get_attribute("id") == "files"
        return chooser

    def layout(label):
        # Test document, scrollable panes and real interactive controls, allowing
        # the intended vertical scroll and truncated long metadata.
        over = page.locator(
            "body,main,.top,.stat,.marks,.choices,.choose,.learning,.gridlist,.drawer-title,.sample-heading,.g-legend,.growbar,.segment,.drawer,.player,.panel-head,.transport,.inputbox"
        ).evaluate_all(
            "els=>els.filter(e=>e.clientWidth>0 && e.scrollWidth>e.clientWidth+2).map(e=>[e.className,e.clientWidth,e.scrollWidth])"
        )
        assert not over, (label, page.viewport_size, over)

    files = []
    for i in range(6):
        name = root / f"Группа {i} - Трек {i}.wav"
        x = np.zeros((16000 * 4, 2), dtype="float32")
        x[2222 + i * 112 : 2410 + i * 112] = 0.05
        sf.write(name, x, 16000)
        files.append(name)
    with launched(root, checkpoint) as url:
        page.goto(url)
        expect(page.locator(".start")).to_be_visible()
        layout("empty")
        dialogs = []

        def record_dialog(chooser):
            dialogs.append(chooser)

        page.on("filechooser", record_dialog)
        for selector in [".rail > .btn", ".start .btn", ".guide [data-act=import]"]:
            choose_audio(selector).set_files([])
            page.keyboard.press("Space")
            page.keyboard.press("Enter")
        assert page.evaluate("""() => {
            const dataTransfer = new DataTransfer();
            dataTransfer.items.add(new File(['test'], 'dropped.wav'));
            const drop = new DragEvent('drop', { bubbles: true, cancelable: true, dataTransfer });
            document.querySelector('main').dispatchEvent(drop);
            return drop.defaultPrevented && !importing;
        }""")
        for label in ["Минимал", "Dub Techno"]:
            click("addgenre")
            page.fill("#newgenre", label)
            click("confirmgenre")
            saved()
        click("unmarked")
        expect(page.locator("h1")).to_have_text("Разметка")
        choose_audio(".drawer-bottom [data-act=import]").set_files(files + [files[0]])
        expect(page.locator(".tracks tbody tr").first).to_be_visible()
        assert len(dialogs) == 4
        page.remove_listener("filechooser", record_dialog)
        print("PASS import buttons, cancel, keyboard, drop and empty annotation")
        expect(page.locator("#wave")).to_be_visible()
        expect(page.locator(".stats .stat .value").first).to_have_text("6")
        click("play")
        expect(page.locator("#readTime")).not_to_have_text("00:00", timeout=6000)
        click("play")
        page.locator("#wave").click(position={"x": 180, "y": 42})
        click("tab:2")
        page.fill("#memo", "Проверка <тега> & сохранения")
        saved()
        click("tab:0")
        for i in range(6):
            click("decide:0:" + ("no" if i % 2 else "yes"))
            click("decide:1:" + ("yes" if i % 2 else "no"))
            saved()
            click("continue")
            expect(page.locator(".player h2")).to_contain_text(f"Трек {(i + 1) % 6}")
        page.fill("#group", "  ГРУППА  2  ")
        saved()
        click("genres")
        click("group:0")
        expect(page.locator("#yesGroups")).to_have_text("2")
        click("annotate")
        page.fill("#group", "Группа 0")
        saved()
        click("genres")
        click("group:0")
        expect(page.locator("#yesGroups")).to_have_text("3")
        page.fill("#rename", "RoMinimal")
        click("rename")
        saved()
        click("train")
        expect(page.locator(".checkline").nth(2)).to_contain_text("Готово")
        if checkpoint:
            click("prepare")
            expect(button("confirmtrain")).to_be_visible()
            click("cancel")
        else:
            expect(button("prepare")).to_be_disabled()
        click("export")
        expect(page.locator(".start")).to_contain_text("ещё не обучена")
        click("annotate")
        with page.expect_download() as a:
            click("backup")
        doc = json.loads(a.value.path().read_text(encoding="utf8"))
        assert len(doc["names"]) == 6 and doc["genres"] == [
            "RoMinimal",
            "Dub Techno",
        ], doc["genres"]
        assert len(doc["annotations"]) == 6 and next(
            iter(doc["notes"].values())
        ).startswith("Проверка")
        assert not (root / "runs").exists()
        print("PASS import, playback, seek, labels, dedup, backup and training guard")
    fixture(root, doc)
    with launched(root, checkpoint) as url:
        page.goto(url)
        expect(page.locator(".stats .stat .value").nth(1)).to_have_text("6")
        click("tab:2")
        expect(page.locator("#memo")).to_have_value("Проверка <тега> & сохранения")
        click("tab:0")
        click("train")
        expect(page.locator("#plot")).to_be_visible()
        click("score:1")
        click("focus:1")
        expect(page.locator(".drawer-body")).to_contain_text("Dub Techno")
        click("export")
        with page.expect_download() as d:
            page.locator('a[href$="head.zip"]').click()
        with zipfile.ZipFile(d.value.path()) as z:
            assert sorted(z.namelist()) == [
                "custom-head.json",
                "custom-head.safetensors",
            ]
            assert (
                hashlib.sha256(z.read("custom-head.safetensors")).hexdigest()
                == json.loads(z.read("custom-head.json"))["weights_sha256"]
            )
        page.set_input_files(
            "#headUpload",
            {
                "name": "head.zip",
                "mimeType": "application/zip",
                "buffer": d.value.path().read_bytes(),
            },
        )
        expect(page.locator("#runPick option")).to_have_count(2, timeout=50000)
        expect(page.locator(".drawer-body")).not_to_contain_text("Отчёты")
        print(
            "PASS restart, saved run, metrics, ZIP export, checksum and re-attachment"
        )
        click("analyze")
        expect(page.locator("#runPick")).to_be_visible()
        picker = page.locator("#runPick")
        expect(picker.locator("option")).to_have_count(3)
        selected = picker.input_value()
        assert selected
        if checkpoint:
            click("infer")
            expect(button("downloadScores")).to_be_visible(timeout=180000)
            with page.expect_download() as d:
                click("downloadScores")
            data = json.loads(d.value.path().read_text(encoding="utf8"))
            assert len(data["original"]) == 519 and [
                a["positive"] for a in data["custom"]
            ] == [True, False]
            print("PASS real MAEST via local HTTP, 519 original + two fixed outputs")
        picker.select_option("")
        expect(button("downloadScores")).to_have_count(0)
        with page.expect_response("**/api/status"):
            click("refresh")
        expect(picker).to_have_value("")
        if checkpoint:
            click("infer")
            expect(button("downloadScores")).to_be_visible(timeout=180000)
            with page.expect_download() as d:
                click("downloadScores")
            base = json.loads(d.value.path().read_text(encoding="utf8"))
            assert base["custom"] == [] and base["original"] == data["original"]
        picker.select_option(selected)
        if checkpoint:
            expect(page.locator("main")).to_contain_text(
                "Сравните результаты своей головы"
            )
        expect(button("downloadScores")).to_have_count(0)
        expect(picker).to_have_value(selected)
        print("PASS group counts and base-only selection with attached heads")
        click("export")
        expect(picker.locator("option")).to_have_count(2)
        page.locator("#runPick").select_option("b" * 32)
        expect(page.locator(".drawer-body")).to_contain_text("Отчёты")
        for width, height in [
            (1600, 1000),
            (1366, 768),
            (1024, 768),
            (430, 918),
            (390, 844),
            (320, 700),
        ]:
            page.set_viewport_size({"width": width, "height": height})
            page.wait_for_timeout(180)
            for section in ["annotate", "genres", "train", "analyze", "export"]:
                if width <= 1180:
                    click("rail")
                click(section)
                page.wait_for_timeout(150)
                layout(section)
            print(f"PASS five screens {width}x{height}")
        page.set_viewport_size({"width": 1366, "height": 768})
        short = root / "Short - Pulse.wav"
        sf.write(short, np.zeros(4000, dtype="float32"), 16000)
        page.set_input_files("#files", short)
        expect(page.locator(".player h2")).to_contain_text("Pulse")
        click("decide:0:yes")
        saved()
        click("analyze")
        expect(button("infer")).to_be_disabled()
        expect(page.locator("main")).to_contain_text("0,5 секунды")
        click("train")
        expect(button("prepare")).to_be_disabled()
        expect(page.locator(".drawer")).to_contain_text(short.name)
        print("PASS short audio is imported and blocked for ML")
        expect(page.locator("#failure")).to_be_hidden()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--browser")
    parser.add_argument("--checkpoint", type=Path)
    opts = parser.parse_args()
    with tempfile.TemporaryDirectory() as tmp, sync_playwright() as engine:
        b = engine.chromium.launch(
            executable_path=opts.browser,
            headless=True,
            args=["--disable-dev-shm-usage", "--disable-gpu"],
        )
        page = b.new_page(viewport={"width": 1366, "height": 768})
        page.set_default_timeout(8500)
        errors = []
        page.on("pageerror", lambda err: errors.append(str(err)))
        try:
            verify(
                page, Path(tmp), opts.checkpoint.resolve() if opts.checkpoint else None
            )
            assert not errors, errors
        finally:
            if errors:
                print(errors)
            b.close()
