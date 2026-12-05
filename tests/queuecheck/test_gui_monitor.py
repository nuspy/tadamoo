"""Daytime queue items that are checked in the web UI of the Monitor and the shell, on a test server with its own data folder and a headless browser: 2 (review of a change block by block)
and 6 (the wide screen: the automatic interface size, Ctrl+K, Alt+1 to Alt+7)."""
import time

import pytest

from queuecheck.harness import WORK, Browser, Server, browser_exe

pytestmark = [pytest.mark.gui, pytest.mark.skipif(not browser_exe(), reason="no headless browser")]


@pytest.fixture(scope="module")
def app():
    server, browser = Server("monitor"), None
    try:
        browser = Browser()
        yield server, browser
    finally:
        if browser:
            browser.close()
        server.close()


def lines(n):
    return "".join(f"line {i}\n" for i in range(1, n + 1))


# 2. Review of a change in the Changes panel: Keep / Undo per block on a 40-line file edited in two places; the file on disk goes back the way it was, and the page called what the buttons mean
def test_02_review_a_change_block_by_block(app, review):
    server, b = app
    root = WORK / "review-ws"
    root.mkdir(parents=True, exist_ok=True)
    old = lines(40)
    new = old.replace("line 5\n", "line FIVE\n").replace("line 30\n", "line THIRTY\n")
    (root / "f.txt").write_bytes(new.encode())
    server.post("api/changes", {"edits": [{"file": "f.txt", "kind": "modified", "review": {"root": str(root), "old_text": old, "new_text": new}}]})
    b.screen("desktop 1440x900")
    b.open(server.url + "?lang=en")
    b.click("#tab-agent")
    b.wait_for('q("#chg-open") && !q("#chg-open").hidden', "the Changes button")
    if b.ev('return q("#ch-more") && q("#ch-more").offsetParent !== null && q("#ch-more").getAttribute("aria-expanded") === "false"'):
        b.click("#ch-more")                                                                          # a narrow header keeps the buttons under "More"
    b.click("#chg-open")
    b.wait_for('qa("#changes-root .chg-row").length === 1', "the change listed")
    assert "partial" not in b.ev('return q("#changes-root .chg-state").textContent').lower()
    b.ev('q("#changes-root details summary").click(); return 1;')
    b.wait_for('qa("#changes-root .chg-block").length === 2', "the two blocks of the diff")
    shot_before = b.png(WORK / "review-before.png")
    b.calls()                                                                                       # forget what the page asked while it opened
    # Undo of block 2 asks twice: the first press only arms the button
    blocks = b.ev('return qa("#changes-root .chg-block").map(x => x.querySelector(".chg-undo") ? 1 : 0)')
    assert blocks == [1, 1]
    b.ev('qa("#changes-root .chg-block")[1].querySelector(".chg-undo").click(); return 1;')
    assert b.called("POST", "api/changes/review") == [], "the first press must only ask for confirmation"
    assert "sure" in b.ev('return qa("#changes-root .chg-block")[1].querySelector(".chg-undo").textContent').lower() or b.ev('return qa("#changes-root .chg-block")[1].querySelector(".chg-undo").classList.contains("armed")')
    b.ev('qa("#changes-root .chg-block")[1].querySelector(".chg-undo").click(); return 1;')
    b.wait_for("window.__calls.some(c => c.url.includes('api/changes/review'))", "the review call")
    sent = b.called("POST", "api/changes/review", clear=True)
    edit_id = server.get("api/changes")["edits"][0]["id"]
    assert [c["json"] for c in sent] == [{"id": edit_id, "action": "reject", "block": 1}]            # Undo of the second block, not Keep and not another block
    b.wait_for('qa("#changes-root .chg-block").length === 1', "the page shows the one block left", dump="#changes-root")
    on_disk = (root / "f.txt").read_bytes().decode()
    assert "line 30\n" in on_disk and "THIRTY" not in on_disk and "line FIVE\n" in on_disk          # block 2 is back as it was, block 1 untouched
    b.ev('qa("#changes-root .chg-block")[0].querySelector("button:not(.chg-undo)").click(); return 1;')   # Keep of the block that is left
    b.wait_for("window.__calls.some(c => c.url.includes('api/changes/review'))", "the keep call")
    sent = b.called("POST", "api/changes/review")
    assert [c["json"] for c in sent] == [{"id": edit_id, "action": "keep", "block": 0}]
    assert server.get("api/changes")["edits"][0]["review"] == "kept"
    assert (root / "f.txt").read_bytes().decode() == old.replace("line 5\n", "line FIVE\n")
    shot_after = b.png(WORK / "review-after.png")
    review.add("daytime-02", "Revisione di una modifica dal Monitor (Tieni / Annulla per blocco)", ok=True,
               did="Una modifica a due punti di un file di 40 righe è stata messa nel registro; dalla pagina: Annulla sul blocco 2 (due pressioni), poi Tieni sul blocco rimasto.",
               check="Il file torna com'era nel blocco annullato e resta modificato nell'altro; i pulsanti si leggono e si toccano.",
               detail="chiamate della pagina: reject block 1, poi keep block 0; stato finale 'kept'", before=new, after=on_disk, images=[shot_before, shot_after])


# 6. The wide screen: interface size, Ctrl+K and Alt+1..7 on a 3600 px window
@pytest.mark.parametrize("lang", ["en", "it"])
def test_06_wide_screen_shell(app, review, lang):
    server, b = app
    b.screen("wide 3600x1400")
    b.open(server.url + f"?lang={lang}")
    b.wait_for('document.body.style.zoom !== ""', "the interface size to be applied", dump="body")
    assert b.ev("return Number(document.body.style.zoom)") == 1.5                                  # auto size for a window of 3000 to 3799 px
    assert b.audit()["wide"] is False
    tabs = b.ev('return qa(".tabs .tab").map(t => t.dataset.view)')
    for n in range(1, 8):                                                                           # Alt+1 .. Alt+7 follow the tab order
        b.key(str(n), "Digit" + str(n), mods=1)
        b.wait_for(f'q(".tabs .tab[data-view={tabs[n - 1]}]").getAttribute("aria-selected") === "true"', f"Alt+{n} selects {tabs[n - 1]}")
    b.key("k", "KeyK", mods=2)                                                                       # Ctrl+K opens the palette
    b.wait_for('q("#palette").open', "the palette")
    b.type("#pal-input", "pian" if lang == "it" else "plan")
    b.wait_for('qa("#pal-list [role=option], #pal-list li, #pal-list button").length > 0', "the filtered list")
    shown = b.ev('return q("#pal-list").innerText')
    b.key("Enter", "Enter", vk=13)
    b.wait_for('!q("#palette").open', "the palette closes on Enter")
    time.sleep(0.5)
    assert b.ev('return document.querySelector(".tabs .tab[aria-selected=true]").dataset.view') == "plans"
    review.add(f"daytime-06-{lang}", f"Schermo molto largo (3600 px, {lang}): dimensione automatica, Ctrl+K, Alt+1..7", ok=True,
               did="Finestra emulata di 3600x1400: letta la dimensione dell'interfaccia, premuti Alt+1..Alt+7 e Ctrl+K con tasti veri, filtrata la tavolozza e premuto Invio.",
               check="Il testo si legge a distanza normale e nulla è minuscolo; la tavolozza è centrata e leggibile.", detail="zoom automatico 1,5; ogni Alt+n sceglie la scheda n",
               text=shown[:600], images=[b.png(WORK / f"wide-{lang}.png")])


# 1 November (after the awareness features): the tabs move with the arrow keys, Home and End; the "work until done" button in the header calls what it says
def test_awareness_tabs_with_the_keyboard_and_work_until_done(app, review):
    server, b = app
    b.screen("desktop 1440x900")
    b.open(server.url + "?lang=en")
    tabs = b.ev('return qa(".tabs .tab").map(t => t.dataset.view)')
    b.click(f"#tab-{tabs[0]}")
    b.ev(f'q("#tab-{tabs[0]}").focus(); return 1;')
    b.key("ArrowRight", "ArrowRight", vk=39)
    b.wait_for(f'document.body.dataset.view === "{tabs[1]}"', "ArrowRight selects the next tab")
    b.key("End", "End", vk=35)
    b.wait_for(f'document.body.dataset.view === "{tabs[-1]}"', "End selects the last tab")
    b.key("Home", "Home", vk=36)
    b.wait_for(f'document.body.dataset.view === "{tabs[0]}"', "Home selects the first tab")
    b.key("ArrowLeft", "ArrowLeft", vk=37)
    b.wait_for(f'document.body.dataset.view === "{tabs[-1]}"', "ArrowLeft from the first tab goes round to the last")
    b.click("#tab-chat")
    b.wait_for('q("#wud-toggle") && q("#wud-toggle").offsetParent !== null', "the work-until-done button")
    if b.ev('return q("#ch-more") && q("#ch-more").offsetParent !== null && q("#wud-toggle").offsetParent === null'):
        b.click("#ch-more")
    before = b.ev('return q("#wud-toggle").getAttribute("aria-pressed") === "true"')
    b.calls()
    b.click("#wud-toggle")
    b.wait_for(f'q("#wud-toggle").getAttribute("aria-pressed") === "{str(not before).lower()}"', "the button flips")
    sent = b.called("POST", "api/persistence")
    assert [c["json"] for c in sent] == [{"on": not before}]                                         # the page called what the button says
    assert server.get("api/persistence")["on"] is (not before)
    b.click("#wud-toggle")
    b.wait_for(f'q("#wud-toggle").getAttribute("aria-pressed") === "{str(before).lower()}"', "the button flips back")
    review.add("daytime-1nov-awareness", "Schede con le frecce e «Lavora fino in fondo»", ok=True, did="Frecce, Home e End sulle schede con tasti veri; il pulsante in intestazione premuto due volte.",
               check="Il fuoco resta visibile sulla scheda scelta.", detail="chiamata della pagina: POST api/persistence con on invertito, stato sul server uguale", images=[b.png(WORK / "awareness.png")])
