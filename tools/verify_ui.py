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
from backend import audio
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
        HEADLAB_LANGUAGE="ru",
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
    # Chromium doesn't expose local paths. Authorize only the WAV fixtures
    # created by this test, just as the desktop host forwards selected files.
    def link_fixtures(names):
        selected = [root / name for name in names]
        assert all(
            p.resolve().parent == root.resolve() and p.suffix == ".wav"
            for p in selected
        )
        return [audio.link_file(root, path) for path in selected]

    page.expose_function("linkFixtures", link_fixtures)
    page.add_init_script(
        "window.linkAudio = files => window.linkFixtures(files.map(f => f.name))"
    )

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

    def check_help():
        narrow = page.viewport_size["width"] <= 1180
        if narrow:
            click("rail")
        trigger = page.locator('.rail-footer .navbtn[data-act="help"]')
        expect(page.locator('[data-act="help"]')).to_have_count(1)
        expect(trigger).to_have_text("Справка")
        expect(trigger.locator("svg")).to_be_visible()
        expect(page.locator(".rail-footer .module")).to_be_in_viewport(ratio=1)
        guide = page.get_by_role("dialog", name="Справка")
        tabs = guide.get_by_role("tab")
        panel = guide.get_by_role("tabpanel")
        trigger.click()
        expect(guide).to_be_visible()
        page.keyboard.press("Escape")
        page.keyboard.press("Space")
        expect(guide).to_be_hidden()
        if narrow:
            expect(trigger).to_be_hidden()
            click("rail")
        trigger.press("Enter")
        expect(guide).to_be_visible()
        expect(tabs.first).to_be_focused()
        expect(panel).to_contain_text("Dub Techno")
        guide.get_by_role("button", name="У меня уже есть ZIP").click()
        expect(panel).to_contain_text("Подключить ZIP")
        guide.get_by_role("button", name="Далее").click()
        expect(panel).to_contain_text("GET-MODEL.cmd")
        guide.get_by_role("button", name="Назад").click()
        expect(panel).to_contain_text("Скачать разметку")
        for title in [
            "С чего начать",
            "Жанры и треки",
            "Разметка",
            "Обучение",
            "Кандидаты",
            "Отчёт",
            "Распознавание",
            "Экспорт и копии",
            "Частые вопросы",
        ]:
            tab = guide.get_by_role("tab", name=title, exact=True)
            tab.click()
            expect(tab).to_have_attribute("aria-selected", "true")
            expect(panel).to_have_count(1)
            expect(panel).to_have_attribute("id", tab.get_attribute("aria-controls"))
            assert panel.evaluate("p => p.scrollWidth <= p.clientWidth + 1")
        if not narrow:
            original_size = page.viewport_size
            panel.evaluate("p => p.scrollTop = 40")
            for width in (761, 760, 390, 759, 761):
                page.set_viewport_size({"width": width, "height": 600})
                expect(guide.get_by_role("tablist")).to_have_attribute(
                    "aria-orientation", "horizontal" if width <= 760 else "vertical"
                )
                expect(tabs.last).to_be_in_viewport(ratio=0.99)
                expect(tabs.last).to_be_focused()
                assert panel.evaluate("p => p.scrollTop") > 0
            page.set_viewport_size(original_size)
            page.wait_for_timeout(180)
        page.keyboard.press("Home")
        expect(tabs.first).to_be_focused()
        page.keyboard.press("ArrowDown")
        expect(tabs.nth(1)).to_be_focused()
        page.keyboard.press("Escape")
        expect(guide).to_be_hidden()
        expect(button("rail") if narrow else trigger).to_be_focused()

    def check_cancel():
        page.evaluate("""() => {
            const link = window.linkAudio;
            window.linkAudio = () => new Promise(resolve => {
                window.completeImport = () => {
                    window.linkAudio = link;
                    resolve([{ id: '0'.repeat(64), info: {} }]);
                };
            });
            void addFiles([new File([], 'stopped.wav')]);
        }""")
        click("stopImport")
        page.evaluate("() => window.completeImport()")
        expect(button("stopImport")).to_have_count(0)
        assert not page.request.get(url + "/api/state").json().get("names")
        print("PASS cancelled import ignores late results")

    def check_overlapping_tasks():
        page.evaluate("""() => {
            const link = window.linkAudio;
            window.linkAudio = () => new Promise(resolve => {
                window.finishBatch = () => {
                    window.linkAudio = link;
                    resolve([{id: chosen().key, info: {}}]);
                };
            });
            void addFiles([{name: chosen().name}]);
            saveTask = new Promise(resolve => {
                window.finishSave = () => { saveTask = null; resolve(); };
            });
            void infer();
            void infer();
        }""")
        expect(button("stopAnalysis")).to_be_visible()
        expect(button("stopImport")).to_be_visible()
        page.set_viewport_size({"width": 320, "height": 700})
        page.wait_for_timeout(180)
        layout("simultaneous import and analysis")
        click("stopAnalysis")
        page.evaluate("window.finishSave()")
        expect(button("stopAnalysis")).to_have_count(0)
        expect(button("stopImport")).to_be_visible()
        page.set_viewport_size({"width": 1366, "height": 768})
        page.wait_for_timeout(180)
        field = page.locator("#search")
        page.evaluate("query = 'Трек'; render()")
        field.focus()
        field.evaluate("el => el.setSelectionRange(1, 3)")
        page.evaluate("window.finishBatch()")
        expect(button("stopImport")).to_have_count(0)
        expect(field).to_be_focused()
        assert field.evaluate("el => [el.selectionStart, el.selectionEnd]") == [1, 3]
        page.fill("#search", "")
        expect(page.locator(".tracks tbody tr")).to_have_count(6)
        expect(page.locator("#failure")).to_be_hidden()
        print("PASS independent cancellation and focus at end of import")

    def check_row_labels():
        genre = page.locator("#quickGenre")
        genre.select_option("0")
        # Measure the loading state in the click task, before even a cached API reply.
        page.evaluate("""() => {
            window.playerNodes = [...document.querySelectorAll('footer.player,.trackctrl,#vol')];
            window.playerBounds = () => ['.player','.trackctrl','.timeline','.volume'].map(q => {
                const r = document.querySelector(q).getBoundingClientRect();
                return [r.top, r.height];
            });
            window.beforeSwitch = playerBounds();
            window.addEventListener('click', () => {
                if (document.getElementById('loadingWave')) window.whileLoading = playerBounds();
            }, {once:true});
        }""")
        click("listen:1")
        expect(page.locator(".player h2")).to_contain_text("Трек 1")
        expect(button("listen:1")).to_have_attribute("title", "Пауза")
        expect(page.locator("#wave")).to_be_visible()
        assert page.evaluate("window.whileLoading") == page.evaluate(
            "window.beforeSwitch"
        )
        assert page.evaluate("playerBounds()") == page.evaluate("window.beforeSwitch")
        wave = page.locator("#wave").element_handle()
        click("mark:2:yes")
        assert page.evaluate("playerNodes.every(n => n.isConnected)")
        assert wave.evaluate("node => node.isConnected")
        click("loop")
        expect(page.locator("#player")).to_have_js_property("loop", True)
        click("loop")
        click("mute")
        expect(page.locator("#vol")).to_have_value("0")
        click("mute")
        expect(page.locator("#vol")).to_have_value("72")
        assert wave.evaluate("node => node.isConnected")
        expect(page.locator("#player")).to_have_js_property("paused", False)
        expect(page.locator(".player h2")).to_contain_text("Трек 1")
        expect(button("decide:0:unknown")).to_have_attribute("aria-pressed", "true")
        click("listen:1")
        expect(page.locator("#player")).to_have_js_property("paused", True)
        genre.select_option("1")
        button("mark:2:no").press("Enter")
        saved()
        click("track:2")
        expect(button("decide:0:yes")).to_have_attribute("aria-pressed", "true")
        expect(button("decide:1:no")).to_have_attribute("aria-pressed", "true")
        doc = page.request.get(url + "/api/state").json()
        track = next(k for k, name in doc["names"].items() if "Трек 2" in name)
        assert doc["annotations"][track] == {"Минимал": "yes", "Dub Techno": "no"}
        click("decide:1:unknown")
        expect(button("mark:2:unknown")).to_have_attribute("aria-pressed", "true")
        genre.select_option("0")
        click("mark:2:unknown")
        saved()
        click("track:0")
        expect(page.locator("#wave")).to_be_visible()
        print("PASS row playback, per-genre labels, persistence and inspector sync")

    def check_wave_retry():
        # Hold the first response, then let it arrive after another track is selected.
        page.evaluate("""() => {
            const original = window.fetch;
            window.fetch = (url, opts) => {
                if (!url.includes('/info?task=')) return original(url, opts);
                window.fetch = original;
                return new Promise(resolve => {
                    window.finishWave = () => resolve(Response.json({peaks: [42]}));
                });
            };
        }""")
        click("track:3")
        expect(button("stopWave")).to_be_visible()
        click("stopWave")
        expect(button("retryWave")).to_be_visible()
        click("retryWave")
        expect(page.locator("#wave")).to_be_visible()
        click("track:0")
        page.evaluate("window.finishWave()")
        expect(page.locator("#wave")).to_be_visible()
        assert page.evaluate(
            "playerNodes.every(n => n.isConnected) && chosen().peaks.length > 1"
        )
        print("PASS stable player on load, cancellation, retry and late waveform")

    def check_selection():
        page.evaluate("""() => {
            const fetchNow = window.fetch;
            window.fetch = async (url, opts) => {
                if (!url.startsWith('/api/tracks?')) return fetchNow(url, opts);
                window.fetch = fetchNow;
                const reply = await fetchNow(url, opts);
                return new Promise(resolve => { window.finishFilter = () => resolve(reply); });
            };
            window.filterTask = act('filter:1');
        }""")
        page.wait_for_function("() => !!window.finishFilter")
        click("listen:5")
        page.evaluate("async () => { finishFilter(); await filterTask; }")
        expect(page.locator(".player h2")).to_contain_text("Трек 5")
        expect(page.locator("#player")).to_have_js_property("paused", False)
        click("play")
        click("filter:0")
        expect(button("filter:0")).to_have_attribute("aria-pressed", "true")
        click("track:0")
        page.evaluate("seek(2)")
        page.fill("#search", "Трек 5")
        expect(page.locator(".tracks tbody tr")).to_have_count(1)
        click("track:5")
        page.fill("#search", "")
        expect(page.locator(".tracks tbody tr")).to_have_count(6)
        click("track:0")
        expect(page.locator("#readTime")).to_have_text("00:02")
        assert abs(page.locator("#player").evaluate("el=>el.currentTime") - 2) < 0.1
        page.evaluate("seek(0)")
        print("PASS delayed filter and position after reloading track rows")

    def switch_language(code):
        click("settings")
        page.locator("#language").select_option(code)
        with page.expect_navigation():
            click("apply")
        expect(page.locator("html")).to_have_attribute("lang", code)
        expect(page.locator(".rail")).to_be_attached()

    def check_english():
        """Nothing but the owner's data may stay Russian."""

        def russian():
            text = page.evaluate(
                """() => [document.body.innerText, ...[...document.querySelectorAll(
                    '[title],[aria-label],[placeholder]')].flatMap(e =>
                    ['title', 'aria-label', 'placeholder'].map(a => e.getAttribute(a) || ''))].join('\\n')"""
            )
            text = re.sub(r"Группа\s+\d|Трек\s+\d|Мой проект|Русский", "", text)
            return [
                s for s in text.splitlines() if re.search("[а-яё]", s, re.IGNORECASE)
            ]

        before = page.request.get(page.url + "api/state").json()
        switch_language("en")
        for width, height in [(1366, 768), (1024, 768), (390, 844), (320, 700)]:
            page.set_viewport_size({"width": width, "height": height})
            page.wait_for_timeout(180)
            for section in ["annotate", "genres", "train", "hunt", "analyze", "export"]:
                if width <= 1180:
                    click("rail")
                    assert not russian(), (section, russian())
                click(section)
                page.wait_for_timeout(200)
                assert not russian(), (section, russian())
                layout(section)
        page.set_viewport_size({"width": 1366, "height": 768})
        page.wait_for_timeout(180)
        click("help")
        for tab in page.locator("#helpDialog [role=tab]").all():
            tab.click()
            assert not russian(), russian()
        page.keyboard.press("Escape")
        click("settings")
        for summary in page.locator(".modal summary").all():
            summary.click()
        assert not russian(), russian()
        click("cleanup")
        page.locator("#cleanupAll").check()
        click("cleanupReview")
        page.fill("#cleanupWord", "УДАЛИТЬ")
        expect(button("cleanupConfirm")).to_be_disabled()
        page.fill("#cleanupWord", "DELETE")
        expect(button("cleanupConfirm")).to_be_enabled()
        page.keyboard.press("Escape")
        page.keyboard.press("Escape")
        page.keyboard.press("Escape")
        assert page.evaluate(
            "trServer('«Dub» · ответов «Да» — 2. Нужно минимум три.')"
        ) == ("“Dub” · “Yes” answers: 2. At least three are needed.")
        assert (
            page.evaluate("trServer('0,4 с на трек · осталось около 3 мин')")
            == "0.4 s per track · about 3 min left"
        )
        assert page.evaluate("trServer('a - b.wav · Запись обрывается.')") == (
            "a - b.wav · The recording is cut off."
        )
        if os.getenv("HEADLAB_SCREENSHOT"):
            click("train")
            page.wait_for_timeout(300)
            page.screenshot(path=os.environ["HEADLAB_SCREENSHOT"] + ".en.png")
        switch_language("ru")
        after = page.request.get(page.url + "api/state").json()
        assert dict(after, language=None) == dict(before, language=None)
        print("PASS English interface, help and messages, language switch and data")

    def check_candidates(keys):
        """Fixed features and a fixed head. The page never sees a trained model."""
        import torch

        from backend import workflow
        from ml.head import CustomHead
        from ml.pipeline import write_head

        folder = workflow.feature_dir(root, "cpu")
        folder.mkdir(parents=True, exist_ok=True)
        for i, key in enumerate(keys):
            x = np.zeros((2, 768), dtype="float32")
            x[:, 0] = i / 10 - 3  # Track 30 is exactly at the threshold.
            np.savez(folder / f"{key}.npz", logits=np.zeros((2, 519), "float32"), x=x)
        run = root / "runs" / ("d" * 32)
        head = CustomHead(1)
        with torch.no_grad():
            head.weight.zero_()
            head.bias.zero_()
            head.weight[0, 0] = 1
        write_head(run / "head", head, ["House"], SHA, [0.5])
        (run / "run.json").write_text(
            json.dumps(
                {
                    "id": run.name,
                    "labels": ["House"],
                    "thresholds": [0.5],
                    "imported": True,
                }
            )
        )
        rows = page.locator(".hunt-table tbody tr")
        click("hunt")
        expect(page.locator("#libraryState")).to_contain_text("63 из 63")
        expect(page.locator("#rows")).to_contain_text("В этой голове нет")
        page.locator("#quickGenre").select_option("1")
        expect(page.locator("#rows")).to_contain_text("Кандидатов пока нет")
        if not checkpoint:
            expect(button("refreshHunt")).to_be_disabled()
            print("PASS candidate page without the checkpoint")
            return
        click("refreshHunt")
        expect(rows).to_have_count(25)
        expect(rows.first).to_contain_text("Запись 62")
        expect(page.locator(".player h2")).to_have_text("Запись 62")
        assert rows.first.locator(".sure").inner_text() == "96,1%"
        for answer in ("yes", "yes", "no"):
            row = rows.filter(has=page.locator(".mark-unknown")).first
            row.locator(f"[data-act$=':{answer}']").click()
            saved()
        # The confirmed share follows every answer at once.
        expect(page.locator("#confirmed")).to_have_text("2 · 67%")
        expect(
            rows.locator("xpath=self::*[contains(@class,'answered')]")
        ).to_have_count(3)
        # Answered rows stay on this page, the next one starts right after them.
        expect(rows).to_have_count(25)
        click("huntPage:1")
        expect(rows.first).to_contain_text("Запись 37")
        expect(page.locator("#confirmed")).to_have_text("2 · 67%")
        click("huntPage:-1")
        expect(rows.first).to_contain_text("Запись 59")
        page.keyboard.press("ArrowRight")
        expect(page.locator(".player h2")).to_have_text("Запись 58")
        click("order:1")
        expect(rows.first).to_contain_text("Запись 30")
        layout("hunt")
        if os.getenv("HEADLAB_SCREENSHOT"):
            page.screenshot(path=os.environ["HEADLAB_SCREENSHOT"])
        print("PASS candidates, both orders, answers across pages and confirmed share")

    def check_backups(state_url, key):
        def export():
            with page.expect_download() as result:
                click("backup")
            return json.loads(result.value.path().read_text(encoding="utf8"))

        def fail_write(route):
            if route.request.method == "PATCH":
                route.fulfill(status=500, json={"detail": "Test write failed"})
            else:
                route.continue_()

        page.route("**/api/state", fail_write)
        click("mark:62:yes")
        expect(page.locator("#failure")).to_contain_text("Test write failed")
        assert export()["annotations"][key]["Dub"] == "yes"
        assert page.request.get(state_url).json()["annotations"][key]["Dub"] == "no"
        page.route("**/api/state?backup=true", lambda r: r.fulfill(status=500))
        partial = export()
        assert partial["partial"]
        local = partial["local_changes"]
        assert local["edits"][key]["marks"][local["genre_ids"][0]] == "yes"
        page.unroute("**/api/state?backup=true")
        page.unroute("**/api/state")
        click("retry")
        saved()
        click("genres")
        expect(page.locator(".candidates tbody tr").first).to_be_visible()
        remote = page.request.get(state_url)
        doc = remote.json()
        doc["genres"].append("Trance")
        doc["annotations"][key]["Trance"] = "yes"
        assert page.request.put(
            state_url, data=doc, headers={"If-Match": remote.headers["etag"]}
        ).ok
        click("addgenre")
        page.fill("#newgenre", "Ambient")
        click("confirmgenre")
        expect(page.locator("#failure")).to_be_visible()
        conflict = export()
        assert conflict["annotations"][key]["Trance"] == "yes"
        assert "Ambient" not in conflict["annotations"][key]
        assert conflict["local_changes"]["genres"][-1] == "Ambient"
        assert conflict["local_changes"]["genre_ids"][-1] != conflict["genre_ids"][-1]
        print(
            "PASS independent backup after failed write, unavailable database and conflicting genres"
        )

    def layout(label):
        # Test document, scrollable panes and real interactive controls, allowing
        # the intended vertical scroll and truncated long metadata.
        over = page.locator(
            "body,main,.top,.stat,.marks,.choices,.choose,.learning,.gridlist,.drawer-title,.sample-heading,.g-legend,.growbar,.segment,.drawer,.player,.panel-head,.transport,.inputbox"
        ).evaluate_all(
            "els=>els.filter(e=>e.clientWidth>0 && e.scrollWidth>e.clientWidth+2).map(e=>[e.className,e.clientWidth,e.scrollWidth])"
        )
        assert not over, (label, page.viewport_size, over)
        if label in ("annotate", "hunt", "analyze"):
            player = page.locator("footer.player")
            expect(player).to_be_in_viewport(ratio=1)
            bounds = player.bounding_box()
            assert (
                abs(bounds["y"] + bounds["height"] - page.viewport_size["height"]) <= 1
            )
            assert bounds["height"] <= (64 if page.viewport_size["width"] > 720 else 90)
        if label == "annotate":
            expect(page.locator("#quickGenre")).to_be_visible()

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
        check_cancel()
        dialogs = []

        def record_dialog(chooser):
            dialogs.append(chooser)

        page.on("filechooser", record_dialog)
        check_help()
        click("rail")
        expect(button("help").locator("span")).to_be_hidden()
        click("help")
        expect(page.get_by_role("dialog", name="Справка")).to_be_visible()
        page.keyboard.press("Escape")
        click("rail")
        for selector in [
            ".rail > [data-act=import]",
            ".start .btn",
            ".guide [data-act=import]",
        ]:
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
        expect(button("filter:0").locator(".count")).to_have_text("6")
        expect(page.locator(".collection-progress")).to_contain_text("Готово 0 из 6")
        expect(button("filter:0")).to_have_attribute("aria-pressed", "true")
        settings = button("settings")
        settings.press("Enter")
        expect(page.locator("#project")).to_be_focused()
        expect(page.locator(".modal .path")).to_be_hidden()
        page.locator(".modal summary").first.press("Enter")
        expect(page.locator(".modal details").first).to_contain_text("Всего треков")
        page.locator(".modal summary").last.press("Space")
        expect(page.locator(".modal .path")).to_be_visible()
        click("transfer")
        expect(page.locator("#transferStatus")).to_contain_text("Подготовлено 6 из 6")
        page.fill("#nepochs", "201")
        click("apply")
        expect(page.locator("#nepochs")).to_be_focused()
        expect(page.locator("#epochError")).to_be_visible()
        page.fill("#nepochs", "200")
        expect(page.locator("#epochError")).to_be_hidden()
        page.keyboard.press("Escape")
        expect(settings).to_be_focused()
        print("PASS project summary, advanced settings, validation and keyboard focus")
        assert not (root / "audio").exists() and not (root / "preview").exists()
        assert len(list((root / "metadata").glob("*.json"))) == 1
        check_overlapping_tasks()
        check_row_labels()
        check_wave_retry()
        check_selection()
        click("play")
        expect(page.locator("#readTime")).not_to_have_text("00:00", timeout=6000)
        click("play")
        wave = page.locator("#wave")
        wave.click()
        assert abs(page.locator("#player").evaluate("el => el.currentTime") - 2) < 0.1
        click("tab:2")
        page.fill("#memo", "Проверка <тега> & сохранения")
        saved()
        click("tab:0")
        page.keyboard.press("F1")
        expect(page.get_by_role("dialog", name="Справка")).to_be_visible()
        page.keyboard.press("1")
        page.keyboard.press("ArrowRight")
        page.get_by_role("button", name="Закрыть справку").click()
        expect(button("decide:0:unknown")).to_have_attribute("aria-pressed", "true")
        expect(page.locator(".player h2")).to_contain_text("Трек 0")
        click("help")
        page.keyboard.press("Escape")
        page.keyboard.press("Space")
        expect(page.locator("#player")).to_have_js_property("paused", False)
        page.keyboard.press("Space")
        expect(page.locator("#player")).to_have_js_property("paused", True)
        click("decide:0:yes")
        page.keyboard.press("Enter")
        expect(page.locator(".player h2")).to_contain_text("Трек 1")
        click("prev")
        click("decide:0:no")
        page.keyboard.press("Space")
        expect(page.locator("#player")).to_have_js_property("paused", False)
        click("play")
        button("decide:0:unknown").focus()
        page.keyboard.press("Enter")
        expect(button("decide:0:unknown")).to_have_attribute("aria-pressed", "true")
        print("PASS player and annotation hotkeys after pointer and keyboard input")
        for i in range(6):
            click("decide:0:" + ("no" if i % 2 else "yes"))
            click("decide:1:" + ("yes" if i % 2 else "no"))
            saved()
            click("continue")
            expect(page.locator(".player h2")).to_contain_text(f"Трек {(i + 1) % 6}")
        expect(page.locator("#group")).to_have_count(0)
        click("genres")
        click("group:0")
        page.fill("#rename", "RoMinimal")
        rename = page.locator("#rename")
        rename.evaluate("el => el.setSelectionRange(2, 5)")
        page.set_viewport_size({"width": 1365, "height": 768})
        page.wait_for_timeout(180)
        expect(rename).to_have_value("RoMinimal")
        expect(rename).to_be_focused()
        assert rename.evaluate("el => [el.selectionStart, el.selectionEnd]") == [2, 5]
        page.keyboard.press("F1")
        page.set_viewport_size({"width": 1366, "height": 768})
        page.wait_for_timeout(180)
        page.keyboard.press("Escape")
        expect(rename).to_have_value("RoMinimal")
        expect(rename).to_be_focused()
        assert page.request.get(url + "/api/state").json()["genres"][0] == "Минимал"
        click("rename")
        saved()
        click("train")
        expect(page.locator(".checkline").nth(2)).to_contain_text("Хватает")
        if checkpoint:
            click("prepare")
            expect(button("confirmtrain")).to_be_visible()
            click("cancel")
        else:
            expect(button("prepare")).to_be_disabled()
        click("hunt")
        expect(page.locator("#libraryState")).to_contain_text("0 из 6")
        expect(page.locator("#rows")).to_contain_text("Сначала обучите голову")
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
        expect(page.locator(".collection-progress")).to_contain_text("Готово 6 из 6")
        expect(page.locator(".collection-progress .cyan")).to_have_text("100%")
        check_english()
        click("settings")
        page.locator(".modal summary").first.click()
        for answer in ("Да", "Нет"):
            row = page.locator(".modal .detail-row").filter(
                has_text=f"Ответы «{answer}»"
            )
            expect(row.locator("span").last).to_have_text("6")
        page.keyboard.press("Escape")
        click("tab:2")
        expect(page.locator("#memo")).to_have_value("Проверка <тега> & сохранения")
        click("tab:0")
        click("train")
        expect(page.locator("#plot")).to_be_visible()
        click("score:1")
        click("focus:1")
        expect(page.locator(".drawer-body")).to_contain_text("Dub Techno")
        # The status reply redraws the page. Act on the final controls only.
        with page.expect_response("**/api/runs/*"):
            click("export")
        page.wait_for_timeout(150)
        archive = page.locator('a[href$="head.zip"]')
        weights = page.locator('a[href$="custom-head.safetensors"]')
        expect(archive).to_be_visible()
        expect(weights).to_be_hidden()
        page.locator(".space summary").press("Enter")
        expect(weights).to_be_visible()
        page.locator(".space summary").press("Enter")
        expect(weights).to_be_hidden()
        with page.expect_download() as d:
            archive.click()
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
        boundary = page.evaluate("""() => {
            const example = document.createElement('div');
            example.innerHTML = scores([0.599, 0.60, 0.601], ['A', 'B', 'C'], [0.6, 0.6, 0.6]);
            return [...example.querySelectorAll('.confidence .right')].map(el =>
                [el.textContent, el.classList.contains('cyan')]);
        }""")
        assert boundary == [["60,1%", True], ["60,0%", True], ["59,9%", False]]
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
        print("PASS base-only selection with attached heads")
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
            for section in [
                "annotate",
                "genres",
                "train",
                "hunt",
                "analyze",
                "export",
            ]:
                if width <= 1180:
                    click("rail")
                click(section)
                page.wait_for_timeout(150)
                layout(section)
            if width == 320:
                check_help()
            print(f"PASS six screens {width}x{height}")
        page.set_viewport_size({"width": 1366, "height": 768})
        short = root / "Short - Pulse.wav"
        sf.write(short, np.zeros(4000, dtype="float32"), 16000)
        # The delayed resize must not request the old selection over the imported track.
        page.evaluate("""() => {
            const original = window.fetch;
            window.fetch = async (url, opts) => {
                if (url.startsWith('/api/tracks?')) {
                    window.fetch = original;
                    window.dispatchEvent(new Event('resize'));
                    await new Promise(resolve => setTimeout(resolve, 250));
                }
                return original(url, opts);
            };
        }""")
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

        click("annotate")
        page.fill("#search", "Short")
        expect(page.locator(".tracks tbody tr")).to_have_count(1)
        state_url = url + "/api/state"
        before = page.request.get(state_url).json()
        assert len(before["names"]) > 1
        click("clearTracks")
        expect(page.locator("#overlay b")).to_have_text(str(len(before["names"])))
        page.keyboard.press("Escape")
        assert page.request.get(state_url).json() == before
        click("clearTracks")
        click("confirmClear")
        expect(page.locator(".start [data-act=import]")).to_be_visible()
        page.reload()
        expect(page.locator(".start [data-act=import]")).to_be_visible()
        empty = page.request.get(state_url).json()
        for field in ("names", "annotations", "notes", "groups"):
            assert empty[field] == {}
        for field in ("genres", "title", "epochs", "device"):
            assert empty[field] == before[field]
        page.set_input_files("#files", short)
        expect(page.locator(".player h2")).to_contain_text("Pulse")
        page.wait_for_function("!importing && state()[0] === 1")
        assert page.evaluate("chosen().marks.every(m => m === 'unknown')")
        print("PASS cancel, clear filtered collection, reload and reimport")

        click("decide:0:yes")
        saved()
        click("settings")
        page.fill("#project", "Черновик")
        click("cleanup")
        expect(button("cleanupReview")).to_be_disabled()
        answers = page.locator('#cleanupOptions input[value="answers"]')
        genres = page.locator('#cleanupOptions input[value="genres"]')
        genres.check()
        expect(answers).to_be_checked()
        expect(answers).to_be_disabled()
        genres.uncheck()
        expect(answers).not_to_be_checked()
        page.keyboard.press("Escape")
        expect(page.locator("#project")).to_have_value("Черновик")
        click("cleanup")
        answers.check()
        click("cleanupReview")
        click("cleanupConfirm")
        expect(page.locator("#overlay")).to_be_empty()
        assert page.evaluate("chosen().marks.every(m => m === 'unknown')")
        click("settings")
        click("cleanup")
        expect(answers).to_be_disabled()
        page.locator('#cleanupOptions input[value="imported"]').check()
        click("cleanupReview")
        click("cleanupConfirm")
        expect(page.locator("#overlay")).to_be_empty()
        assert page.evaluate("runs.length === 1 && !runs[0].imported")
        click("settings")
        click("cleanup")
        page.set_viewport_size({"width": 320, "height": 700})
        page.locator("#cleanupAll").check()
        expect(page.locator('#cleanupOptions input[value="cache"]')).to_be_checked()
        assert page.locator("#cleanupDialog").evaluate(
            "e => e.scrollWidth <= e.clientWidth"
        )
        click("cleanupReview")
        page.fill("#cleanupWord", "нет")
        expect(button("cleanupConfirm")).to_be_disabled()
        page.keyboard.press("Escape")
        expect(page.locator("#cleanupAll")).to_be_checked()
        click("cleanupReview")
        page.fill("#cleanupWord", "УДАЛИТЬ")
        click("cleanupConfirm")
        expect(page.locator(".start [data-act=import]")).to_be_visible()
        page.set_viewport_size({"width": 1366, "height": 768})
        page.reload()
        expect(page.locator(".start [data-act=import]")).to_be_visible()
        assert page.evaluate("!runs.length && !kinds.length && !state()[0]")
        assert page.request.get(state_url).json()["title"] == before["title"]
        assert short.exists() and not list((root / "links").iterdir())
        print("PASS selective answers, imported models and full project reset")

        # Exercise page boundaries in all three lists without adding audio to the project.
        keys = [f"{i:064x}" for i in range(63)]
        large = {
            "genres": ["Dub", "House"],
            "names": {k: f"Группа {i} - Запись {i}.wav" for i, k in enumerate(keys)},
            "annotations": {k: {"Dub": "yes", "House": "unknown"} for k in keys},
        }
        tag = page.request.get(state_url).headers["etag"]
        assert page.request.put(state_url, data=large, headers={"If-Match": tag}).ok
        page.reload()
        expect(page.locator(".tracks tbody tr")).to_have_count(12)
        click("track:11")
        click("next")
        expect(page.locator(".player h2")).to_have_text("Запись 12")
        expect(button("track:12")).to_have_attribute("aria-selected", "true")
        click("prev")
        expect(button("track:11")).to_have_attribute("aria-selected", "true")
        page.fill("#search", "ЗАПИСЬ 62")
        expect(button("track:62")).to_be_visible()
        click("mark:62:no")
        saved()
        assert (
            page.request.get(state_url).json()["annotations"][keys[62]]["Dub"] == "no"
        )
        click("genres")
        expect(page.locator(".candidates tbody tr")).to_have_count(25)
        click("morepage")
        expect(button("show:25")).to_be_visible()
        click("tab:1")
        expect(page.locator(".drawer-body [data-act^='show:']")).to_have_count(25)
        click("examples:1")
        expect(page.locator(".drawer-body [data-act='show:25']")).to_be_visible()
        click("analyze")
        expect(page.locator("#audioPick option")).to_have_count(25)
        page.fill("#audioSearch", "запись 62")
        expect(page.locator("#audioPick option[value='62']")).to_have_count(1)
        page.select_option("#audioPick", "62")
        expect(page.locator(".player h2")).to_have_text("Запись 62")
        expect(page.locator("#failure")).to_be_hidden()
        print("PASS paged track lists, page-boundary navigation and indexed search")
        check_candidates(keys)
        click("annotate")
        page.fill("#search", "запись 62")
        expect(button("track:62")).to_be_visible()
        page.locator("#quickGenre").select_option("0")
        check_backups(state_url, keys[62])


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
