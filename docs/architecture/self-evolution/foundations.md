# Fondamenta: cosa esiste, cosa si unisce, cosa è nuovo

Tre colonne: **esiste** (codice presente, citato), **da unire** (si ottiene collegando pezzi esistenti),
**nuovo** (da scrivere).

## Conoscenza di sé

| Bisogno | Esiste | Da unire | Nuovo |
|---|---|---|---|
| Sapere cosa si è | `awareness.self_model` (limiti e abitudini, fisso per sessione), `self_status`, note `[state]` (`capstate.py`) | aggiungere al blocco una riga con dove leggere il modello di sé | — |
| Mappa dei sorgenti | `repomap.py` (classi e funzioni per file, con `ast`), `repodiagram.py` (grafo degli import in Mermaid, senza modello) | puntarli sulla radice di TaDaMoo e salvare il risultato | grafo delle chiamate tra funzioni, non solo tra moduli |
| Strumenti disponibili | `tools/registry.py` (nome, descrizione, classe d'effetto), `cold_tools.py` | esportare il registro con il file che registra ogni strumento | — |
| Abilità, plugin, server MCP | `capabilities.py` (albero con indice FTS5), `discovery/`, `skillmanager/`, `mods/` | già interrogabile: va solo collegato al modello di sé | dipendenze tra abilità |
| Rotte HTTP e pagine | `serve/handler.py`, `serve/tests/test_gui_features.py` (54 righe: funzione, pagina, file JS, rotta) | il catalogo dei test diventa l'elenco delle funzioni attese | — |
| Opzioni del motore | `data/flags.toml` (fonte unica), `tools/flags/gen.py` | lettura diretta | — |
| Funzioni proprie del motore | `BASALT_PLUS_FEATURE_TESTS` in `CMakeLists.txt` | lettura diretta | — |
| Ambiente | `environment.py`, `serve/hardware.py`, `serve/doctor.py` | — | — |
| Versione | file `VERSION`, `docs/releases/`, storia di git | — | identificativo della build in esecuzione, esposto dal server |
| Storia dello sviluppo | `taskboard.py`, `roadmap.py`, `docs/roadmap.json` (150 nodi con fatti, decisioni, rischi) | è già una storia leggibile da codice | legame tra nodo, commit e misura |

## Giudizio sul proprio lavoro

| Bisogno | Esiste | Da unire | Nuovo |
|---|---|---|---|
| Esito dei task | `lessons.py` (lezioni in Markdown, `outcomes.jsonl`), `learned/` (tracce dei task riusciti, schede di convenienza) | raggruppare gli esiti per strumento e per modulo | — |
| Chiamate fallite | diario dell'agente, `audit.py` (registro a catena di hash), `serve/traces_api.py` | contare i fallimenti per strumento e messaggio d'errore | attribuire un errore al file che lo genera |
| Costo | `llm_usage_log.jsonl`, `step_log.py`, `serve/totals.py` | — | — |
| Confronto tra versioni | `replay.py` (stesse risposte registrate, harness nuovo), `eval/` (insiemi di task, prove isolate, rapporto) | usarli come prova prima e dopo una modifica | insieme di task fisso «di sé» |
| Controlli del progetto | `project_profile.py` (trova test, linter, build), `gate.py` (li esegue a fine turno, spento) | elenco dei comandi di verifica di TaDaMoo stesso | — |

## Modifica e ritorno indietro

| Bisogno | Esiste | Da unire | Nuovo |
|---|---|---|---|
| Copia dei file prima di una modifica | `checkpoints.py` (qualunque cartella, fuori dalla cartella di lavoro), `rewind.py` (dice anche cosa non si annulla) | accenderli per le scritture sui sorgenti | — |
| Diario delle modifiche | `serve/changes.py`, `serve/review.py` (tenere o annullare un blocco alla volta) | la revisione a blocchi è già la schermata di approvazione | — |
| Copia isolata con ramo | `worktrees.py` (copia per task, applica come modifiche in attesa, mai un commit) | sostituita qui da un clone fisso (scelta 1) | gestore dei checkpoint git con commit e marcatori |
| Unione a tre vie | `merge/` (usata da importatore, abilità, connettori) | per riportare una modifica su sorgenti che nel frattempo sono cambiati | — |
| Controllo di sintassi | `syntax_check.py`, `lsp.py` | — | — |
| Analisi d'impatto | — | grafo degli import + mappa + catalogo | **nuovo**: chi chiama, chi è chiamato, quali test coprono |

## Costruzione e avvio

| Bisogno | Esiste | Da unire | Nuovo |
|---|---|---|---|
| Costruire i pacchetti | `compile_and_package.ps1` (setup Windows), flusso CI per Linux | — | build in una cartella di versione, senza toccare quella attiva |
| Avviare e fermare | `Avvia-TaDaMoo.ps1`, `Ferma-TaDaMoo.ps1`, `tools/windows/supervisor/` (servizio, canale, helper elevato) | — | — |
| Riavviare da dentro | `tadamoo/restart.py`, `POST /api/admin/restart`; codici 75 (altro modello) e 76 (riavvio) | — | codice di uscita «installa la candidata» |
| Ripartire dopo una caduta | `Supervisor.cs`: attese di 2, 5, 10, 30, 60 s; `/health` letto ogni 15 s e solo riportato | — | **nuovo**: dopo un aggiornamento, cadute ripetute fanno tornare alla versione di prima |
| Sospendere il lavoro | stato `dormant` e evento `restart_stopped` in `serve/agent_sessions.py`, registro dei task che sopravvive al riavvio | — | attesa della fine dei turni in corso prima di uscire |
| Controlli all'avvio | `serve/doctor.py`, `serve/config_check.py`, `/health` | — | elenco dei componenti critici con esito, letto dal supervisore |

## Permessi e controllo

| Bisogno | Esiste | Da unire | Nuovo |
|---|---|---|---|
| Livelli | `permissions.py` (sola lettura, predefinito, auto), per canale (`permission_level.py`), regole allow e deny, modo piano | regole deny sui percorsi dei sorgenti finché la funzione è spenta | modo dell'auto-evoluzione, per classe di rischio |
| Domande alla persona | `serve/approvals.py`, `questions.py`, pagina delle richieste | — | richiesta legata all'hash del diff, che scade se il diff cambia |
| Contenuti non fidati | `rule_of_two.py` (fatti U, P, E per conversazione), `untrusted.py` | il fatto U di una conversazione segna le proposte che ne nascono | — |
| Registro non alterabile | `audit.py` (catena di hash, non ferma chi riscrive tutto il file) | — | copia del registro fuori dalla portata del modello |
| Strato che il modello non può cambiare | — | — | **nuovo**: oggi il supervisore sta negli stessi sorgenti, e al livello `admin` `elevated.py` dà al modello i diritti del servizio |

## Tre fatti che cambiano il disegno

1. **Il programma in esecuzione è la cartella dei sorgenti.** L'icona in esecuzione parte da
   `E:\Projects\basalt\tools\windows\tray\bin\out`, e `Avvia-TaDaMoo.ps1` avvia il Python della `.venv` della
   propria cartella con `-m serve.server` (verificato); la catena trovata dal modello il 7 dicembre è la
   stessa. In `C:\Program Files\Tadamoo` c'è solo una versione di ottobre. Una modifica a un file Python è attiva al riavvio successivo, voluto o no. Non
   serve compilare nulla per il server: la «compilazione» riguarda il motore C++, l'app desktop, il supervisore
   e l'app Android.
2. **Nessun percorso è protetto.** Non esiste un elenco di file che il modello non può scrivere, e la shell
   non passa da `outside_path`.
3. **Il supervisore riavvia per sempre la stessa cartella.** Un difetto che fa cadere il server all'avvio
   diventa una caduta ogni 60 secondi, senza ritorno a una versione sana.
