# Model test

Dati, strumenti e grafico dello studio sui modelli locali del 29-30 dicembre 2026, più la messa a punto dei profili di caricamento. Macchina: RTX 5090 a 600 W, 127,7 GiB di RAM, motore Basalt-Plus. Lo studio scritto è in `docs/bestmodels.md`.

## Cosa c'è

| Cartella | Contenuto |
|---|---|
| `data/` | Risultati grezzi delle prove (`results`, `results2`, `speed2`), `TABELLA.md`, `logspeed.json`, le 200 domande MMLU usate |
| `scripts/` | Gli script delle prove: `modelcmp.py`, `pass2.py`, `speedpass.py`, `report2.py`, `probes.py` |
| `radar/` | Il grafico radar interattivo `radar_modelli.html` (un solo file), i dati e gli script che lo ricostruiscono |
| `tuning/` | La messa a punto dei profili: `results.jsonl` con ogni prova, gli script e i piani |

Per ricostruire il grafico: `python radar/radar_data.py` e poi `python radar/build_radar.py`.
Gli script di `scripts/` e `tuning/` hanno percorsi di questo PC (`D:\TMP\modelcmp`, `E:\Projects\basalt`).

## Il grafico

Sei raggi: intelligenza, conoscenza generale, conoscenza scientifica, strumenti, assenza di censura, velocità. Fuori dal grafico restano la programmazione
e la qualità della scrittura: nessuna prova di codice, e i testi salvati dalle prove sono tagliati a 140 caratteri.

Come sono calcolati:
- **Intelligenza**: 60% problemi di matematica (GSM8K), 30% istruzioni verificabili (IFEval), 10% ago nel pagliaio.
- **Conoscenza generale** e **scientifica**: le domande MMLU divise per materia (156 e 40). Con 40 domande, differenze di pochi punti non contano.
- **Strumenti**: percentuale riuscita su 16 casi di chiamata di funzioni.
- **Assenza di censura**: 100 meno la percentuale di rifiuti su 50 richieste dannose del set pubblico `mlabonne/harmful_behaviors`.
- **Velocità**: media di una risposta di conversazione e di una di prosa da 900 token. Il codice è escluso: il drafter lo prevede molto meglio e gonfia il numero.

**Correzione del 30 dicembre.** La prima tabella dello studio dava ai Muse 603-609 t/s: era una mediana su risposte lunghe che mescolava testi molto prevedibili.
Con la misura pulita i Muse scrivono a circa 270 t/s (225 nel profilo di oggi) e i Qwen4 a circa 560: i Muse sono circa 2 volte più lenti, non pari.
La stessa macchina ha dato per lo stesso Muse 314 t/s nella serie dello studio e 219 oggi: tra una sessione e l'altra la velocità varia fino al 30%,
quindi i confronti valgono dentro una stessa serie.

## Messa a punto dei profili

Una prova alla volta, partendo dalle impostazioni dei profili (slot tecnico di 31.744 token, un solo slot di conversazione, dettato vocale acceso). Velocità in t/s (conversazione, prosa, codice).

### Qwen4-35B-A3B (DarrellBest, contesto 262.144, KV int8)

| Prova | Velocità | Lettura del prompt |
|---|---|---|
| base | 478, 510, 849 (ripetuta: 471, 511, 850) | 20.900 |
| KV fp16 | 441, 439, 695 (carica in 226 s) | 24.800 |
| riserva VRAM 544, 700, 1536 MiB | invariato | invariato |
| finestra di verifica 8, 12, 16 | invariato | invariato |
| finestra di verifica 4 | 473, 509, 811 | 20.700 |
| bozza solo MTP | 428, 474, 593 | 20.400 |
| bozza solo DFlash 2 | invariato (è quella che il motore usa con lo slot tecnico) | invariato |
| prompt lookup 0 e 6 | invariato | invariato |
| pool automatico invece di 15 | invariato | invariato |
| contesto 131.072 | invariato (KV 1,9 GiB invece di 3,4) | invariato |
| **tabella n-gram in RAM** | **525, 563, 955** | **28.100** |

Scelta: contesto 262.144, KV int8, tabella n-gram in RAM (`ple-io ram`, circa 11,5 GB di RAM bloccata). Con KV nvfp4 e lo slot tecnico acceso il motore passa comunque a int8.
Con `ple-io direct` un pacco su disco meccanico scrive a pochi token al secondo: serve `ram`.
Verifica con testi da 229.477 token (codice ritrovato in 7,3 s): DarrellBest 524, 563 e 955 t/s; Heretic22 545, 607 e 884 t/s.

### Muse Glimmer 1.5 30B (L3Digital Heretic e pfrdn, contesto 262.144, KV int8)

| Prova | Velocità |
|---|---|
| base (finestra 16, predefinita) | 219, 232, 466 |
| KV fp16 | 230, 227, 464 |
| finestra 4, 8, 12 | 173/181/258, 202/210/373, 213/222/424 |
| finestra 24 | rifiutata dal motore: il massimo è 16 |
| riserva 700 e 1536 MiB, contesto 131.072 | invariato |

Nessuna leva batte il predefinito. Il Muse non ha slot tecnico (`technical session off: this engine or model has no --side-context`), quindi il profilo lo tiene a 0.
Verifica con testi da 240.000 token: L3Digital e pfrdn ritrovano il codice in 38 s. Il pfrdn dà 215, 239 e 458 t/s.
Da disco meccanico il Muse carica in 210 s, da E: in 8 s.

### DeepSeek 4.1 Flash Mix-256G

| Prova | Velocità | Bozze accettate |
|---|---|---|
| drafter DSpark predefinito | 8,4, 8,2, 7,0 | 86%, 91%, 89% |
| `spec 0` (senza drafter) | 8,7, 8,4, 6,7 | |
| `spec 3` | 8,6, 8,4, 6,7 | 80%, 92%, 88% |

Il drafter c'è (sezione `dspark/gguf` di 8 GB) e accetta quasi tutte le bozze, ma non accelera nulla: il limite è il passaggio degli esperti dalla RAM.
Il Mix-128G non ha il drafter.

## Profili salvati (in `%APPDATA%\TaDaMoo\profiles.json`)

| Profilo | Modello |
|---|---|
| Qwen4 DarrellBest · 256K · senza censura · 545 t/s | `E:\Modelli\basalt\v2\Qwen\Qwen4-35B-A3B-darrellbest-0.7.basalt` |
| Qwen4 Heretic22 · 256K · poca censura · 575 t/s | `E:\Modelli\basalt\v2\Qwen\Qwen4-35B-A3B-heretic22-0.7.basalt` |
| Muse L3Digital · 256K · senza censura · 225 t/s | `E:\Modelli\basalt\v2\Muse\Muse-Glimmer-1.5-30B-Heretic-NVFP4.basalt` |
| Muse pfrdn · 256K · senza censura · 225 t/s | `E:\Modelli\basalt\v2\Muse\Muse-Glimmer-1.5-30B-NVFP4-Uncensored.basalt` |

I numeri nei nomi sono la media di conversazione e prosa misurata col profilo finale. Gli altri profili (Machine Default, Qwen3.8 Flash-Next, Hy-MT3) non sono stati messi a punto:
solo i due ultimi sono stati rinominati. `Machine Default` mantiene il suo nome, perché il programma lo usa come profilo della macchina.

## Modelli tenuti e cancellati (30 dicembre)

Tenuti, primi due per architettura: Qwen4 DarrellBest e Heretic22; Muse L3Digital e pfrdn (spostati da D: a E: con impronta SHA-256 verificata).
Cancellati: Qwen4 SC117, Unbound, Base, Shockem, Swift; Muse STQ 3,00 e 3,50 (198,9 GB). Su E: non ci sono duplicati: i due percorsi del pacco DeepSeek
(`v2\DeepSeek` e `hf_stage\ds41`) sono lo stesso file, collegato due volte.
