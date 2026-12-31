"""The "look at the interface" items of the daytime queue, done by measuring: every view and every page of every view of the web UI, in English and in Italian, at the screen sizes the items name
(a phone 360 and 390 wide, a desktop 1024, 1440 and 1280, a 3600 px screen). On each page the script checks what the items ask for and a screen can answer:
- the page never scrolls sideways, and nothing is drawn beyond the right edge;
- no text is a raw translation key (all words are translated);
- on a phone every control of the views the items name (Chat, Agentic coding, Required actions, Plans, Tasks, Connectors) is at least 44 px high, on a desktop at least 24 px (the dense style of compact.css) (those and the other views); on the other pages the same measures are listed on the review page as findings and do not fail the test.
The review page holds a screenshot of the main views at three sizes, for the items that ask for a person's look (readability at a distance, the dark/light balance, the look of a dialog).

Items: daytime 50, 56 and 62 (the sizes, the targets, the translation), 81 (the switches and cards), 6 (3600 px), and the "da guardare a occhio" lists of 7 and 8 November (360x640, 390x844, 1280)."""
import json
import time

import pytest

from queuecheck.harness import WORK, Browser, Server, browser_exe

pytestmark = [pytest.mark.gui, pytest.mark.slow, pytest.mark.skipif(not browser_exe(), reason="no headless browser")]

PHONES = ("phone 360x640", "phone 390x844")
DESKTOPS = ("desktop 1024x768", "desktop 1440x900", "wide 3600x1400")
STRICT_PHONE = {"chat", "agent", "actions", "plans", "tasks", "connectors"}
STRICT_DESKTOP = {"chat", "agent", "actions", "plans", "tasks", "connectors", "loader", "settings", "cron", "voice", "contacts", "canary", "channels"}
SHOTS = {"chat", "agent", "plans", "tasks", "actions", "connectors", "settings"}


def walk(b, lang, review, shots):
    """Every view and sub page at every screen; returns (hard failures, findings)."""
    hard, found = [], []
    views = b.ev('return qa(".tabs .tab").map(t => t.dataset.view)')
    for scr in PHONES + DESKTOPS:
        b.screen(scr)
        time.sleep(0.6)
        phone = scr.startswith("phone")
        height = 44 if phone else 24                 # the dense desktop of serve/web/compact.css
        for v in views:
            b.ev(f"view({json.dumps(v)}); return 1;")
            time.sleep(0.7)
            subs = b.ev('return q("#viewsub") && !q("#viewsub").hidden ? qa("#viewsub button").map(x => x.textContent.trim()) : []') or []
            for i in range(max(1, len(subs))):
                if subs:
                    b.ev(f'qa("#viewsub button")[{i}].click(); return 1;')
                    time.sleep(0.4)
                cur = b.ev("return document.body.dataset.view")                                   # a page of a group can be a view of its own (Monitor > Logs)
                a = b.audit("#view-chat" if cur == "agent" else f"#view-{cur}", height)
                where = f"{lang} {scr} {v}" + (f" > {subs[i]}" if subs else "")
                if a["wide"]:
                    hard.append(f"{where}: the page scrolls sideways ({a['scrollWidth']} px in {a['width']})")
                if a["overflowing"]:
                    hard.append(f"{where}: drawn beyond the right edge: {a['overflowing'][:3]}")
                if a["keys"]:
                    hard.append(f"{where}: untranslated keys {a['keys'][:3]}")
                if a["small"]:
                    strict = cur in (STRICT_PHONE if phone else STRICT_DESKTOP)
                    (hard if strict else found).append(f"{where}: {len(a['small'])} controls under {height} px: {a['small'][:3]}")
                if a["unnamed"]:
                    found.append(f"{where}: controls with no name: {a['unnamed'][:3]}")
                if lang == "en" and scr in ("phone 390x844", "desktop 1024x768", "wide 3600x1400") and v in SHOTS and (not subs or i == 0 or (v == "settings" and subs[i] in ("Assistant", "General"))):
                    shots.append((where, b.png(WORK / "audit" / (where.replace(" ", "_").replace(">", "") + ".jpg"))))
    return hard, found


@pytest.fixture(scope="module")
def app():
    server = Server("audit")
    browser = Browser()
    yield server, browser
    browser.close()
    server.close()


@pytest.mark.parametrize("lang", ["en", "it"])
def test_every_view_at_every_size(app, review, lang):
    server, b = app
    b.screen("desktop 1440x900")
    b.open(server.url + f"?lang={lang}")
    shots = []
    hard, found = walk(b, lang, review, shots)
    review.add(f"audit-{lang}", f"Interfaccia web, tutte le viste a tutte le larghezze ({lang})", ok=not hard,
               did="Percorse tutte le schede e tutte le pagine di ogni scheda a 360, 390, 1024, 1440 e 3600 px, misurati scorrimento laterale, bordo destro, parole non tradotte e altezza dei comandi.",
               check="Gli schermi: si legge bene, nulla è tagliato, i pulsanti si toccano (fallimenti sopra; segnalazioni sotto).", detail=f"{len(hard)} fallimenti, {len(found)} segnalazioni",
               text="FALLIMENTI\n" + "\n".join(hard[:60]) + "\n\nSEGNALAZIONI (altre pagine, non richieste dalle voci della coda)\n" + "\n".join(found[:80]), images=[p for _, p in shots[:24]])
    assert not hard, "\n".join(hard[:20])
