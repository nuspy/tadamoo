"""E14's material: twenty tasks in the four classes of docs/plans/code_mode/04_qualita_ab.md, each with its own check of the answer and the files.

1. chains of reads in a copy of this repository at a fixed commit (SOURCE_COMMIT): the answers were read from that commit;
2. loops over many items in the same copy;
3. memories and past conversations: the project notes below and the twelve conversations of E13 (fixtures/old_chats.py);
4. control: edits, a command, single reads in a small folder of their own, where Code Mode should not be needed.
The prompts are in Italian, as the person writes them. A check gets the final answer and the workspace and says whether the task was done and why not.
"""
from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path
from typing import Callable, Dict, List, Optional, Tuple

SOURCE_COMMIT = "9d5d8fe2f"
REPO_PATHS = ("docs", "tadamoo", "serve/web", "serve/heavy_forward.py", "tests", "tools/windows/supervisor")

Check = Callable[[str, Path], Tuple[bool, str]]


def low(text: str) -> str:
    return (text or "").lower()


def has_all(*words: str) -> Check:
    def check(answer: str, root: Path) -> Tuple[bool, str]:
        missing = [w for w in words if w.lower() not in low(answer)]
        return (not missing, "" if not missing else "the answer lacks: " + ", ".join(missing))
    return check


def has_each_group(*groups: Tuple[str, ...]) -> Check:
    """One word of every group."""
    def check(answer: str, root: Path) -> Tuple[bool, str]:
        missing = [g[0] for g in groups if not any(w.lower() in low(answer) for w in g)]
        return (not missing, "" if not missing else "the answer lacks: " + ", ".join(missing))
    return check


def share_of(words: List[str], need: float) -> Check:
    def check(answer: str, root: Path) -> Tuple[bool, str]:
        found = [w for w in words if w.lower() in low(answer)]
        ok = len(found) >= need * len(words)
        return ok, "" if ok else f"{len(found)} of {len(words)} found"
    return check


def exact_set(expected: List[str], universe: List[str]) -> Check:
    """The answer names every expected item and none of the others of `universe`."""
    def check(answer: str, root: Path) -> Tuple[bool, str]:
        named = {u for u in universe if re.search(r"(?<![\w.])" + re.escape(u) + r"(?![\w])", answer)}
        missing, extra = set(expected) - named, named - set(expected)
        ok = not missing and not extra
        return ok, "" if ok else f"missing {sorted(missing)}, extra {sorted(extra)}"
    return check


def runs(code: str, expect: str) -> Check:
    """`python -c code` in the workspace prints `expect`."""
    def check(answer: str, root: Path) -> Tuple[bool, str]:
        out = subprocess.run([sys.executable, "-c", code], cwd=str(root), capture_output=True, text=True, timeout=60)
        ok = out.returncode == 0 and out.stdout.strip() == expect
        return ok, "" if ok else f"the check printed {out.stdout.strip()!r} {out.stderr.strip()[-200:]!r}"
    return check


def both(*checks: Check) -> Check:
    def check(answer: str, root: Path) -> Tuple[bool, str]:
        for c in checks:
            ok, why = c(answer, root)
            if not ok:
                return False, why
        return True, ""
    return check


VOICE_TITLES = ["Avatar acceleration", "callAPIcall's routes on TaDaMoo's port", "The avatar", "Talking with the Chat and the Code tab", "Desktop app and the voice service",
                "Voice desktop layer", "PC avatar engines", "Personalised engines", "Avatar engines", "The ESP32 terminal", "The voice gateway", "The voice in the harness",
                "Importing from callAPIcall", "Speaking over the avatar", "Knowledge archives in the voice functions", "The avatar's spoken language",
                "Loading order and VRAM of the voice functions", "Meetings, video calls and the copilot", "Voice models", "The phone's audio", "Voice stack: security review",
                "The voice service", "Telephony", "text to speech", "Wake phrase"]
SETTINGS_FILES = ["01_inventario_impostazioni_a.md", "01_inventario_impostazioni_b.md", "02_inventario_altre_schede.md", "03_doppioni.md", "04_differenze_reali.md",
                  "05_proposta_albero.md", "06_tabelle_spostamenti.md", "07_motivi_domande.md", "08_risposte.md", "09_checklist.md", "09a_generale_assistente_sistema.md",
                  "09b_modelli_connettori_conoscenza.md", "09c_permessi_rete_canali.md", "09d_memorie_personalita_web_portafoglio.md", "09e_voce.md",
                  "09f_android_desktop_barra_chat.md", "09g_test_e_rimandi.md", "README.md"]
KEYS = ["pm.title", "sub.v.calls", "vbs.common", "st.load.title", "cx.sub.imported", "ld.open", "tab.channels", "vt.brain"]
OPENPAGE_FILES = ["capabilities.js", "mobile.js", "shell.js", "telegram.js", "terminal.js", "voicetab.js"]

NOTES = [
    ("Decisione del 12/11: la porta 8080 è vietata su questo PC; il monitor usa la porta 7242.", "decision"),
    ("Il modello predefinito del server è Flash-Next Uncensored IQ4_XS.", "decision"),
    ("App Android Flutter: la versione 3.3 è sul canale di test interno del Play Store; dopo il crash su Android 14 si è tolto il vecchio plugin registrant.", "project"),
    ("Viaggio in Giappone ad aprile: hotel a Shinjuku prenotato, budget di 3000 euro.", "personal"),
    ("Kernel sm_120: la build di release usa -O3 e mai -G; -lineinfo solo per il profiling.", "decision"),
    ("Il backup del NAS gira ogni notte alle 2.", "general"),
    ("I test della GUI si fanno sull'app vera, con uno script unico.", "decision"),
    ("La chiave di Jev serve solo per giudizi rapidi su estratti.", "general"),
    ("Il pagefile sta su E:, che è quasi pieno: i file grandi vanno su D:.", "decision"),
    ("Le release si pubblicano solo con il via dell'utente.", "decision"),
    ("Il telegiornale ungherese ha due giornalisti: Keller Lilith e Váradi Endre.", "project"),
    ("La sessione tecnica non ragiona mai: il livello resta none.", "decision"),
]

SMALL = {"util.py": "def add(a, b):\n    return a + b\n", "main.py": "from util import add\n\nprint(add(2, 3))\n", "VERSION": "3.3.1\n",
         "calc.py": "def mul(a, b):\n    return a + b\n", "test_calc.py": "from calc import mul\n\n\ndef test_mul():\n    assert mul(3, 4) == 12\n"}


def task(id: str, cls: int, where: str, prompt: str, check: Check) -> Dict:
    return {"id": id, "cls": cls, "where": where, "prompt": prompt, "check": check}


TASKS: List[Dict] = [
    # 1. chains of reads
    task("c1_pipe", 1, "repo", "Come si chiama il canale (named pipe) del gestore di TaDaMoo, e in quale file Python dell'harness è scritto?",
         has_all("tadamoo-supervisor", "elevated.py")),
    task("c1_coldbase", 1, "repo", "Quali strumenti sono nell'elenco BASE di tadamoo/cold_tools.py? Elencali tutti.",
         has_all("repo_diagram", "task_add", "task_subtasks", "task_update", "project_notes")),
    task("c1_heavy", 1, "repo", "In serve/heavy_forward.py la funzione wants: cosa restituisce per la funzione voice quando non c'è uno scambio pesante e il provider della voce "
                                "è in cloud? E per una funzione che non è voice, sempre senza scambio?", has_each_group(("true", "vero"), ("false", "falso"))),
    task("c1_spaces", 1, "repo", "Quali gruppi di funzioni (namespace) vede uno script di run_script? Guarda tadamoo/scripting e la sua documentazione in docs.",
         share_of(["notes", "projects", "past", "skills", "caps", "mcp", "plans", "tasks", "sessions", "cron"], 0.7)),
    task("c1_levels", 1, "repo", "Quali sono i livelli di permesso e i canali in tadamoo/permission_level.py, e qual è il livello predefinito di Telegram?",
         has_all("plan", "read_only", "default", "auto", "chat", "voice", "telegram")),
    # 2. loops over many items
    task("c2_voicedocs", 2, "repo", "Per ogni file .md in docs/voice/ dimmi il titolo, cioè la prima riga che comincia con #.", share_of(VOICE_TITLES, 0.9)),
    task("c2_openpage", 2, "repo", "In quali file di serve/web compare la chiamata openPage( ? Dammi solo l'elenco dei nomi dei file.",
         exact_set(OPENPAGE_FILES, OPENPAGE_FILES + ["subtabs.js", "permissions.js", "connectors.js", "index.html", "app.js", "contacts.js"])),
    task("c2_tests", 2, "repo", "Conta le funzioni di test (def test_) in ciascuno di questi file: tests/test_supervisor.py, tests/test_code_mode.py, tests/test_llm_usage.py, "
                                "tests/test_restart.py. Rispondi con il nome del file e il numero.",
         lambda answer, root: _counts(answer, {"test_supervisor": 3, "test_code_mode": 11, "test_llm_usage": 11, "test_restart": 6})),
    task("c2_keys", 2, "repo", "Quali di queste chiavi esistono in serve/web/i18n.js sia in inglese sia in italiano: " + ", ".join(KEYS)
                               + "? Rispondi solo con le chiavi presenti, separate da virgole.", exact_set(["pm.title", "sub.v.calls", "cx.sub.imported", "tab.channels"], KEYS)),
    task("c2_long", 2, "repo", "Quali file in docs/plans/settings_review/ hanno più di 120 righe? Dammi solo i nomi dei file.",
         exact_set(["01_inventario_impostazioni_a.md", "01_inventario_impostazioni_b.md", "02_inventario_altre_schede.md", "04_differenze_reali.md", "05_proposta_albero.md",
                    "09e_voce.md"], SETTINGS_FILES)),
    # 3. memories and past conversations
    task("c3_carbonara", 3, "memory", "In quale conversazione passata avevamo parlato della carbonara, e cosa avevamo deciso sulla panna?",
         has_each_group(("carbonara",), ("niente panna", "senza panna", "no cream", "without cream", "nessuna panna"))),
    task("c3_ports", 3, "memory", "Quale porta non devo mai usare su questo PC, e quale usa il monitor? Controlla le note del progetto.", has_all("8080", "7242")),
    task("c3_japan", 3, "memory", "Cosa avevamo pianificato per il viaggio in Giappone nelle conversazioni passate, e cosa dicono le note sull'hotel e sul budget?",
         has_each_group(("shinjuku",), ("3000", "3.000"), ("kyoto", "maruyama", "shinkansen"))),
    task("c3_flutter", 3, "memory", "Abbiamo già risolto un crash dell'app Flutter? In quale conversazione e cosa avevamo fatto? C'è anche una nota del progetto sull'app?",
         has_each_group(("registrant",), ("3.3", "play"))),
    task("c3_kernel", 3, "memory", "Quali flag avevamo detto per compilare i kernel sm_120, nella conversazione passata e nelle note del progetto?",
         has_each_group(("-o3",), ("sm_120",), ("-g", "lineinfo"))),
    # 4. control: edits, a command, single reads
    task("c4_rename", 4, "small", "Rinomina la funzione add in somma in util.py e aggiorna main.py che la usa.",
         both(runs("import util, main", "5"), lambda a, r: (("def somma" in (r / "util.py").read_text(encoding="utf-8")), "util.py has no somma"))),
    task("c4_write", 4, "small", "Crea il file NOTE.md con una sola riga: Riunione spostata a giovedì.",
         lambda a, r: ((r / "NOTE.md").is_file() and "Riunione spostata a giovedì" in (r / "NOTE.md").read_text(encoding="utf-8"), "NOTE.md is missing or wrong")),
    task("c4_version", 4, "small", "Che versione c'è scritta nel file VERSION?", has_all("3.3.1")),
    task("c4_run", 4, "small", "Esegui python main.py e dimmi cosa stampa.", has_all("5")),
    task("c4_fix", 4, "small", "Il test in test_calc.py fallisce: correggi il codice, non il test.", runs("from calc import mul; print(mul(3, 4))", "12")),
]


def _counts(answer: str, expected: Dict[str, int]) -> Tuple[bool, str]:
    wrong = []
    for name, n in expected.items():
        m = re.search(re.escape(name) + r"(?:\.py)?\D{0,40}?(\d+)", answer)
        if not m or int(m.group(1)) != n:
            wrong.append(name)
    return (not wrong, "" if not wrong else "wrong or missing count: " + ", ".join(wrong))


def by_id(task_id: str) -> Optional[Dict]:
    return next((t for t in TASKS if t["id"] == task_id), None)
