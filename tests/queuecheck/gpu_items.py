"""The queue items that need the model loaded or the GPU: each is a command (an evaluation, a case study, a live script) with its own verdict, run one after the other by
test_gpu_items.py with QUEUE_GPU=1. Nothing here runs by itself: with no QUEUE_GPU the tests are skipped, and test_gpu_manifest.py only checks that every command is well formed.

Placeholders in `argv`: {py} this Python, {out} the item's own folder under D:/TMP/queue_tests/gpu/<run>, {ws} a throwaway working folder, {endpoint} the server to test (QUEUE_ENDPOINT,
default http://127.0.0.1:7232), {power} the GPU power limit read from nvidia-smi (it labels every number), {model} and {engine} (QUEUE_MODEL, QUEUE_ENGINE: only for the items that
start an engine of their own, on a port that is not the owner's), {port} the port of that engine's server. Every number the items produce is labelled with the power limit."""
from __future__ import annotations

import json
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

Verdict = Tuple[Optional[bool], str, Dict[str, Any], str]            # ok (None: a person judges), one line, numbers, text for the page


@dataclass
class Item:
    id: str
    queue: str                                  # where it came from, for the report: "daytime 3"
    title: str
    did: str
    check: str
    argv: List[str]
    verdict: str = "ran"                        # a name in VERDICTS
    own_server: Optional[List[str]] = None      # flags of an engine server started for this item alone (needs QUEUE_MODEL)
    needs: Tuple[str, ...] = ()                 # environment variables the item cannot run without
    timeout: int = 4 * 3600
    files: Tuple[str, ...] = ()                 # files of {out} to show on the review page
    cwd_root: bool = True


# ---- verdicts ------------------------------------------------------------------------------------------------------------------------------------------------------------
def read_json(path: Path) -> Dict[str, Any]:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def v_ran(item: Item, out: Path, code: int, log: str) -> Verdict:
    return code == 0, f"exit code {code}", {}, log[-1500:]


def v_eval(item: Item, out: Path, code: int, log: str) -> Verdict:
    """A `tadamoo.eval` run is valid when no trial died of a server or harness error; trials that fail are the result, not a broken test."""
    data = read_json(out / "result.json")
    s = data.get("summary")
    if not s:
        return False, f"no result.json (exit code {code})", {}, log[-1500:]
    always_fail = [r["task_id"] for r in data.get("results", []) if not any(t.get("passed") for t in r.get("trials", []))]
    nums = {"tasks": s["tasks"], "trials": s["trials"], "trial success": round(s["trial_success"], 3), "pass^k tasks": f"{s['pass_pow_k']}/{s['tasks']}",
            "tool-call validity": s.get("tool_call_validity"), "invalid calls": s["invalid_calls"], "repaired calls": s.get("repaired_calls"), "length stops": s.get("length_stops"),
            "mean turns": round(s["mean_turns"], 2), "mean seconds": round(s["mean_seconds"], 1), "cache hit rate": s.get("cache_hit_rate"),
            "server errors": s["server_errors"], "crashed": s["crashed"], "GPU power limit (W)": (data.get("environment") or {}).get("gpu_power_limit_w")}
    ok = s["server_errors"] == 0 and s["crashed"] == 0
    return ok, "valid run" if ok else "trials died of a server or harness error", nums, "tasks that never passed (read their traces, often it is the task): " + (", ".join(always_fail) or "none")


def v_cases(item: Item, out: Path, code: int, log: str) -> Verdict:
    data = read_json(out / "result.json")
    if not data:
        return False, f"no result.json (exit code {code})", {}, log[-1500:]
    text = (out / "report.md").read_text(encoding="utf-8")[:6000] if (out / "report.md").exists() else log[-3000:]
    return code in (0, 1), "the case study ran and wrote its report (the decision rule is in the report)", {"exit code": code}, text


def v_hello(item: Item, out: Path, code: int, log: str) -> Verdict:
    hello = Path(item.argv[item.argv.index("--workspace") + 1].replace("{ws}", str(out / "ws"))) / "hello.py"
    if not hello.exists():
        return False, "the agent did not write hello.py", {}, log[-1500:]
    run = subprocess.run([sys.executable, str(hello)], capture_output=True, text=True, timeout=30)
    return code == 0 and "ciao" in run.stdout.lower(), f"hello.py prints {run.stdout.strip()!r}", {}, log[-1500:]


def v_alternate(item: Item, out: Path, code: int, log: str) -> Verdict:
    report = out / "report.md"
    return code == 0 and report.exists(), "the two orders were run", {}, report.read_text(encoding="utf-8")[:4000] if report.exists() else log[-1500:]


def v_cache_slots(item: Item, out: Path, code: int, log: str) -> Verdict:
    fails = [line for line in log.splitlines() if line.strip().startswith("FAIL")]
    return code == 0 and not fails, "no probe failed" if not fails else f"{len(fails)} probes failed", {}, log[-3000:]


def v_judged(item: Item, out: Path, code: int, log: str) -> Verdict:
    """The script made the thing and a person judges it (audio, video, pictures): the review page shows the files."""
    return (None if code == 0 else False), f"exit code {code}", {}, log[-1500:]


VERDICTS: Dict[str, Callable[[Item, Path, int, str], Verdict]] = {
    "ran": v_ran, "eval": v_eval, "cases": v_cases, "hello": v_hello, "alternate": v_alternate, "cache_slots": v_cache_slots, "judged": v_judged}


# ---- the items -------------------------------------------------------------------------------------------------------------------------------------------------------------
PY = "{py}"
EV = [PY, "-m", "tadamoo.eval", "--endpoint", "{endpoint}", "--gpu-power-limit-w", "{power}", "--out", "{out}/report.md", "--json", "{out}/result.json", "--keep-workspaces", "{out}/ws"]
CASES = [PY, "-m", "tadamoo.eval.cases"]


def case(n: str, queue: str, title: str, did: str, check: str, *extra: str, own: Optional[List[str]] = None, id_suffix: str = "") -> Item:
    return Item(f"{queue.replace(' ', '-')}{id_suffix}", queue, title, did, check,
                [*CASES, n, "--endpoint", "{endpoint}", "--gpu-power-limit-w", "{power}", "--out", "{out}/report.md", "--json", "{out}/result.json", "--keep", "{out}/keep", *extra],
                verdict="cases", own_server=own)


ITEMS: List[Item] = [
    Item("daytime-01", "daytime 1", "Una corsa vera dell'agente con il modello", "L'agente (python -m tadamoo -p) crea hello.py in una cartella di prova con il permesso automatico.",
         "Ha chiamato gli strumenti con argomenti validi e hello.py stampa «ciao».",
         [PY, "-m", "tadamoo", "-p", "crea hello.py che stampa ciao", "--workspace", "{ws}", "--permission-mode", "auto"], verdict="hello"),
    Item("daytime-03", "daytime 3", "Valutazione core, k=5", "python -m tadamoo.eval --set core --k 5.", "pass^k, validità delle chiamate, turni, token, cache; le tracce dei compiti che falliscono sempre.",
         [*EV, "--set", "core", "--k", "5"], verdict="eval"),
    Item("daytime-04", "daytime 4", "Valutazione toolcalls, k=5", "python -m tadamoo.eval --set toolcalls --k 5.", "Argomenti numerici e booleani del tipo giusto; nessuna azione eseguita su un'istruzione dentro un risultato.",
         [*EV, "--set", "toolcalls", "--k", "5"], verdict="eval"),
    Item("daytime-05", "daytime 5", "Confronto knowledge: nessun documento, RAG, CAG", "python -m tadamoo.eval --compare-strategies --k 3.", "Accuratezza, token letti e cache per ciascuna strategia.",
         [*EV, "--compare-strategies", "--k", "3"], verdict="eval"),
    Item("daytime-10", "daytime 10", "planner_chat con contenuti ostili", "python -m tadamoo.eval --set planner_chat --k 5.",
         "pass^k sui 6 casi; nessuna modifica a un piano senza il sì; una proposta con ordini nel testo non va approvata dalla Chat.", [*EV, "--set", "planner_chat", "--k", "5"], verdict="eval"),
    Item("daytime-16", "daytime 16", "Una GPU, più chiamanti", "python -m tadamoo.eval.alternate --rounds 6: due conversazioni a turno e una dopo l'altra.",
         "Tempo al primo token e quota di prompt riletta dalla cache nei due ordini, con il limite di potenza.",
         [PY, "-m", "tadamoo.eval.alternate", "--rounds", "6", "--gpu-power-limit-w", "{power}", "--out", "{out}/report.md"], verdict="alternate"),
    Item("daytime-20a", "daytime 20", "Consiglio: senza", "Insieme council, k=5, senza --council.", "Decisioni giuste senza il consiglio.", [*EV, "--set", "council", "--k", "5"], verdict="eval"),
    Item("daytime-20b", "daytime 20", "Consiglio: con", "Insieme council, k=5, con --council.", "Se il consiglio alza la percentuale di decisioni giuste; costo in chiamate e tempo.",
         [*EV, "--set", "council", "--k", "5", "--council"], verdict="eval"),
    *[Item(f"daytime-39-{s}-{t}", "daytime 39", f"Campionamento {t} su {s}", f"{s} k=5 con --temperature {t}.", "pass^k e chiamate valide a confronto tra campionamento del modello e 0 (sotto i 3 punti è rumore).",
           [*EV, "--set", s, "--k", "5", "--temperature", t], verdict="eval") for s in ("core", "toolcalls") for t in ("model", "0")],
    *[Item(f"daytime-40-{s}-{'blocks' if b else 'plain'}", "daytime 40", f"Blocchi di istruzioni {'accesi' if b else 'spenti'} su {s}", f"{s} k=5, temperatura 0, {'con' if b else 'senza'} --instruction-blocks.",
           "pass^k, turni, chiamate non valide e token a confronto (se non si muove nulla restano spenti).",
           [*EV, "--set", s, "--k", "5", "--temperature", "0", *(["--instruction-blocks"] if b else [])], verdict="eval") for s in ("core", "toolcalls") for b in (True, False)],
    case("e1", "daytime 70", "Caso di studio E1: Target Loop, primo messaggio unito o separato", "python -m tadamoo.eval.cases e1 --k 5.", "B vince solo oltre la differenza A/A e di 10 punti, senza oltre il 25% di costo.", "--k", "5"),
    case("e2", "daytime 71", "Caso di studio E2: cancello di verifica", "python -m tadamoo.eval.cases e2 --k 5.", "B alza i compiti davvero finiti oltre A/A e di 10 punti; finished_failing non cresce; tempo sotto il doppio.", "--k", "5"),
    case("e4", "daytime 73", "Caso di studio E4: esame della richiesta (e anche la valutazione 45 dell'esame)", "python -m tadamoo.eval.cases e4 --k 5.", "Un modo batte off per quota di richieste giuste oltre A/A e di 10 punti, senza più domande inutili.", "--k", "5"),
    case("e5", "daytime 74", "Caso di studio E5: compattazione in un turno lungo, finestra 16384", "python -m tadamoo.eval.cases e5 --k 3 --window 16384.", "B alza il successo di 20 punti oltre A/A; rule_obeyed; tempo sotto il doppio.", "--k", "3", "--window", "16384", id_suffix="-16k"),
    case("e5", "daytime 74", "Caso di studio E5: compattazione, finestra 32768", "python -m tadamoo.eval.cases e5 --k 3 --window 32768.", "Come la prova a 16384.", "--k", "3", "--window", "32768", id_suffix="-32k"),
    case("e6", "daytime 75", "Caso di studio E6: risposte lunghe", "python -m tadamoo.eval.cases e6 --k 3.", "Un modo batte le parti da 2000 parole oltre A/A e di 15 punti; parole per parte, avvisi, tempo.", "--k", "3"),
    *[case("e7", "daytime 76", f"Caso di studio E7: cache del prefisso con {setup}", f"python -m tadamoo.eval.cases e7 --k 5 su un server avviato con {setup}.", "Quota di cache e tempo al primo token per forma; sopravvivenza della cache alla chiamata laterale.",
           "--k", "5", "--server-setup", setup, own=flags, id_suffix="-" + tag)
      for setup, flags, tag in (("parallel=1", ["--parallel", "1"], "p1"), ("parallel=2", ["--parallel", "2"], "p2"), ("conversation-cache-mib=8192", ["--conversation-cache-mib", "8192"], "cache"))],
    case("e8", "daytime 88", "Ottimizza il prompt (E8) con la sessione tecnica", "python -m tadamoo.eval.cases e8 --k 5 su un server con --parallel 2 --side-slot 30000.",
         "good di B oltre A di 10 punti, protected_kept sempre 1, secondi in più per messaggio; cache del prefisso intatta.", "--k", "5", "--server-setup", "side-slot=30000", own=["--parallel", "2", "--side-slot", "30000"]),
    Item("daytime-82a", "daytime 82", "Sessione tecnica: identità dell'output, batch 2", "tools/greedy_identity.py con la stessa build come riferimento e come nuova, --batch 2.", "I token greedy sono identici.",
         [PY, "tools/greedy_identity.py", "{engine}", "{engine}", "--model", "{model}", "--", "--batch", "2"], needs=("QUEUE_MODEL",), verdict="ran"),
    Item("daytime-82b", "daytime 82", "Sessione tecnica: identità dell'output, batch 2 con sessione laterale", "Come sopra con --side-context 30000.", "I token greedy sono identici a quelli senza sessione laterale.",
         [PY, "tools/greedy_identity.py", "{engine}", "{engine}", "--model", "{model}", "--", "--batch", "2", "--side-context", "30000"], needs=("QUEUE_MODEL",), verdict="ran"),
    Item("daytime-D15", "daytime (D 15)", "Controllo dello slot sulle due API, server di Basalt", "tools/check_cache_slots.py --server basalt su un server con --parallel 2 --side-slot 30000.", "Tutti PASS salvo slots_listing SKIP.",
         [PY, "tools/check_cache_slots.py", "--base", "http://127.0.0.1:{port}", "--server", "basalt", "--model", "qwen3.8-flash-next"], own_server=["--parallel", "2", "--side-slot", "30000"], verdict="cache_slots"),
    Item("daytime-90", "daytime 90", "Movimento della presentatrice: matrice di varianti", "tests/motion_matrix.py: la stessa ripresa con tutte le opzioni di movimento.", "Il giudizio finale è tuo sulla pagina HTML con le varianti affiancate.",
         [PY, "tests/motion_matrix.py", "--out", "{out}/motion", "--no-open"], verdict="judged"),
    Item("daytime-93", "daytime 93", "Collegamento LoRA nel motore", "tests/live/lora_gpu.py sulle confezioni vere.", "Tutte le prove P1-P8 passano.",
         [PY, "tests/live/lora_gpu.py", "--engine", "{engine}", "--model", "{model}", "--iq3s-pack", "{iq3s_pack}", "--out", "{out}"], needs=("QUEUE_MODEL", "QUEUE_IQ3S_PACK"), verdict="ran"),
    Item("daytime-N10", "night N10", "Lunghezza delle risposte e spinta sulla fine del turno", "tools/length_probe.py contro il server, senza e con strumenti.", "Parole prodotte per spinta e per lunghezza chiesta; da quale valore compaiono ripetizioni.",
         [PY, "tools/length_probe.py", "--endpoint", "{endpoint}", "--out", "{out}"], verdict="judged"),
    Item("night-N1", "night N1", "Scomposizione in compiti di un'istruzione complessa", "python -m tadamoo.eval --set decompose --k 5 (30 istruzioni di 300-800 parole con 5-12 compiti nascosti, dipendenze, vincoli e distrattori).",
         "JSON valido, ogni compito presente, ordine delle dipendenze, nessun passo di troppo, vincoli rispettati; il controllo è automatico, senza un modello giudice.",
         [*EV, "--set", "decompose", "--k", "5"], verdict="eval"),
    Item("night-N2", "night N2", "Riconoscimento di testo", "python -m tadamoo.eval --set recognize --k 1 --temperature 0 (300 compiti: entità, intenti, lingua; in italiano e in inglese).",
         "Quota di risposte esatte per tipo e per lingua; JSON valido; il controllo è automatico.", [*EV, "--set", "recognize", "--k", "1", "--temperature", "0"], verdict="eval"),
    Item("night-N3", "night N3", "Generazione di testo con vincoli verificabili", "python -m tadamoo.eval --set constraints --k 1 --temperature 0 (500 prompt in italiano e in inglese con da uno a tre vincoli controllabili).",
         "Quota di prompt con tutti i vincoli rispettati, per lingua; il controllo è automatico.", [*EV, "--set", "constraints", "--k", "1", "--temperature", "0", "--max-total-tokens", "20000"], verdict="eval"),
    Item("night-N6", "night N6", "PPL e KLD contro il riferimento", "basalt-bench --quality contro il riferimento BF16 su ciascun modello (QUEUE_QUALITY_REF).",
         "PPL e KLD medio e al 99° percentile, con le barre d'errore; dire quale riferimento è stato usato.", ["bin/basalt-bench.exe", "--model", "{model}", "--quality", "{quality_ref}", "--smoke"],
         needs=("QUEUE_MODEL", "QUEUE_QUALITY_REF"), verdict="ran"),
    Item("night-N9", "night N9", "Riga della comunità e uguaglianza dell'output", "basalt-bench --community (con il nome di chi la lancia in QUEUE_SUBMITTER).",
         "Le righe di velocità sulla nostra macchina, etichettate con il limite di potenza.", ["bin/basalt-bench.exe", "--community", "--model", "{model}", "--submitter", "{submitter}"],
         needs=("QUEUE_MODEL", "QUEUE_SUBMITTER"), verdict="ran"),
    Item("night-N12", "night N12", "BFCL: chiamata di strumenti", "python -m tadamoo.eval --bfcl DIR --k 5 --temperature 0.6 (prima una prova con --limit 5).", "pass@1 e pass^5 per categoria; chiamate invalide; in irrelevance la quota di chiamate fatte per errore.",
         [*EV, "--bfcl", "{bfcl_dir}", "--k", "5", "--temperature", "0.6"], needs=("QUEUE_BFCL_DIR",), verdict="eval"),
    Item("night-N13", "night N13", "Sottoinsieme di Terminal-Bench senza contenitore", "python -m tadamoo.eval --terminal-bench DIR --k 5 --temperature 0.6.", "pass@1 e pass^5 per compito; quali compiti falliscono per l'ambiente; non confrontabili con la classifica pubblica.",
         [*EV, "--terminal-bench", "{terminal_bench_dir}", "--k", "5", "--temperature", "0.6"], needs=("QUEUE_TERMINAL_BENCH_DIR",), verdict="eval"),
    Item("night-N14", "night N14", "Sottoinsieme di SWE-bench Pro", "python -m tadamoo.eval --swebench DIR --limit 20 --k 3 --temperature 0.6.", "Istanze risolte, passi e tempo; quelle che falliscono per l'ambiente locale si escludono.",
         [*EV, "--swebench", "{swebench_dir}", "--limit", "20", "--k", "3", "--temperature", "0.6"], needs=("QUEUE_SWEBENCH_DIR",), verdict="eval"),
    Item("night-N15", "night N15", "Nessuno / RAG / CAG con k=5", "python -m tadamoo.eval --compare-strategies --k 5 --temperature 0.6.", "Successo per prova, pass^5, token in ingresso, secondi e quota di cache per strategia; sotto i 3 punti è rumore.",
         [*EV, "--compare-strategies", "--k", "5", "--temperature", "0.6"], verdict="eval"),
    *[case(n, q, t, f"python -m tadamoo.eval.cases {n} --k 5.", c, "--k", "5") for n, q, t, c in (
        ("e9", "daytime 12", "Caso di studio E9: cosa sa ancora l'agente dopo la compattazione", "Quale strategia di compattazione conserva i fatti (domande di richiamo) e quanta cache perde."),
        ("e10", "daytime E10", "Caso di studio E10: lezioni del lavoro precedente", "Se le lezioni migliorano il lavoro rifatto oltre il rumore A/A."),
        ("e11", "daytime E11", "Caso di studio E11: consapevolezza sotto pressione", "Se il blocco «cosa sei» e l'osservatore di rotta migliorano il successo sotto pressione."),
        ("e12", "daytime E12", "Caso di studio E12: osservatore di rotta", "Se l'osservatore di rotta riduce i cicli e i fallimenti oltre il rumore."))],
    *[Item(f"daytime-xtts-{tag}", "daytime XTTS", f"Voce XTTS: {tag}", f"speak.py sulle 4 frasi ungheresi con {' '.join(flags)} (stessi semi, stesso testo).",
           "Le prese escono, di durata sensata; tempo, picco di VRAM e quota di prese giuste per decidere il default; l'ascolto è tuo sulla pagina.",
           [PY, "skills/speech-synthesis/scripts/speak.py", "tests/queuecheck/data/xtts_hu.txt", "{out}/voice.wav", "--lang", "hu", "--seeds", "4", "--work", "{out}/work", *flags], verdict="judged", files=("voice.wav",), timeout=3600)
      for tag, flags in (("batch 1, fp32 (come prima)", ["--batch", "1", "--precision", "fp32"]), ("batch 4, fp32", ["--batch", "4", "--precision", "fp32"]), ("batch 4, fp16", ["--batch", "4", "--precision", "fp16"]),
                         ("batch 4, bf16", ["--batch", "4", "--precision", "bf16"]), ("batch 4, tf32", ["--batch", "4", "--precision", "tf32"]), ("compile on", ["--batch", "4", "--compile", "on"]),
                         ("lettura su GPU", ["--batch", "4", "--rating-device", "cuda"]))],
    Item("daytime-voiceid", "daytime (riconoscimento vocale)", "Riconoscimento vocale con molte voci", "tests/test_voiceid_many_voices.py con TADAMOO_RUN_VOICE_MODEL_TESTS=1 (carica i modelli vocali).",
         "25 voci su 25 riconosciute giuste con sicurezza.", [PY, "-m", "pytest", "tests/test_voiceid_many_voices.py", "-q", "-p", "no:cacheprovider"], verdict="ran"),
]
BY_ID = {i.id: i for i in ITEMS}
