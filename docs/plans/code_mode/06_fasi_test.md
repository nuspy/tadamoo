# 6. Fasi, file da toccare, test, misura e A/B

Ogni fase si chiude con commit piccoli `area: cosa fa`, su un branch e in un worktree propri.
- Il merge in master solo con il via dell'utente.
- Il servizio TaDaMoo non si riavvia senza l'utente.
- Gli sforzi indicati sono **stimati**.

## Fase 0: misura (nessun cambiamento per il modello). 0,5–1 giorno

File:
- `tadamoo/audit.py`: `call_details` con `result_chars` e, più avanti, `script`, `in_context`;
- `tadamoo/agent_loop.py`: `proceed` passa la dimensione del risultato (`agent_loop.py:886`);
- `tadamoo/llm/usage.py`: campo `ms` in `record` e report per richiesta che unisce l'audit;
- `tadamoo/llm/client.py:457` e `serve/service.py:2009`: misura della durata attorno alla chiamata;
- la pagina Usage (frontend di Models > Providers): colonne per richiesta.

Test:
- `tests/` unità sul report con log finti;
- poi sull'app vera: una chat dalla GUI con tre letture di fila. Il report deve dare 3 righe di strumenti, con `result_chars` uguali ai caratteri mostrati nella card, e i `ms` delle chiamate.

Dopo il merge e il riavvio deciso dall'utente: una settimana d'uso normale. È la base.

## Fase 1: `run_script` e il cancello. 3–4 giorni

File:
- `tadamoo/scripting/__init__.py` (nuovo): il ciclo di righe JSON preso da `personal_skills/runner.py`, che ora lo importa da qui;
- `tadamoo/scripting/runtime/tadamoo_tools.py` (nuovo): `call`, `result`, `ToolError`, e la generazione del modulo con le firme;
- `tadamoo/scripting/tool.py` (nuovo): `register_run_script(registry, agent, ...)`;
- `tadamoo/tools/registry.py`: `python_signature`; `describe` con la riga `Python:`;
- `tadamoo/cold_tools.py`: `tool_help` risponde per ogni strumento;
- `tadamoo/agent_loop.py`: `call_from_script` (gate senza messaggi, eventi con `parent`, checkpoint unico, recinto se da fuori);
- `tadamoo/sandbox/guard/tadamoo_guard.py`: la modalità «solo chiamate», se l'utente sceglie l'opzione B;
- `tadamoo/stack.py`:
  - registrazione accanto a `register_extra_tools` (`stack.py:1102`);
  - `run_script` in `OWN_TIME_LIMIT`;
  - il paragrafo nel blocco `discipline`;
- opzione `--code-mode` (default spento fino all'A/B) in `add_agent_arguments`, e l'interruttore in Settings > General > Inference settings, accanto a `--no-cold-tools`;
- frontend della chat (web, desktop, Android): card dello script con il codice e le chiamate rientrate sotto.

Test di unità:
- firme generate per schemi veri;
- un errore di argomenti torna come `ToolError` con il suggerimento;
- Stop chiude lo script e le chiamate in corso.

**Test di equivalenza del cancello** (il più importante).
- Per ogni livello (`plan`, `read_only`, `default`, `auto`) e per una serie di chiamate (lettura, scrittura, shell, uscita web, MCP, con un segreto nell'argomento per la Rule of Two), la stessa chiamata fatta direttamente e da uno script deve dare:
  - la stessa decisione;
  - le stesse domande alla persona;
  - lo stesso record di audit, a parte `script`.
- Prima con un registro finto, poi sull'app vera.

Test sull'app vera, dalla GUI, nella stessa istanza e in sequenza:
1. chat a livello `default`: «cerca X e leggi le prime due pagine». Lo script parte, le chiamate compaiono rientrate, l'audit ha 3 record con `script`;
2. stessa chat: uno script che scrive un file. Arriva la domanda di permesso a metà script; si risponde no, lo script riceve `ToolError` e la risposta lo dice;
3. Stop durante uno script lungo: tutto si ferma, la chat resta usabile;
4. chat a livello `auto` con lettura web e poi invio di un segreto fuori: la Rule of Two chiede come per le chiamate dirette;
5. stesso giro da Telegram al suo livello, e da un nodo del planner.

Per ogni passo si controlla che la funzione chiamata nel backend e i suoi argomenti siano quelli dello script. La pagina HTML di revisione mostra le card e la risposta per il giudizio della persona.

## Fase 2: le fonti come funzioni. 2–3 giorni

File:
- `tadamoo/scripting/runtime/tadamoo_tools.py`: gli spazi `mcp`, `caps`, `skills`, `notes`, `projects`, `me`, `sessions`, `plans`, `tasks`, ognuno solo come involucro di uno strumento esistente;
- `tadamoo/memory.py`: il registro dei progetti scritto da `MemoryStore` alla scrittura; il nuovo strumento `project_notes`, di sola lettura e a freddo;
- `tadamoo/capabilities.py`: niente di nuovo. `mcp.<server>.<tool>` passa da `read_capability` / `call_capability`.

Test:
- unità sul registro dei progetti (scrittura atomica, sola lettura degli altri database);
- sull'app vera, «cosa avevamo deciso su X e in quale chat?» in una chat nuova: lo script chiama `notes.search`, `past.search` e `sessions.list`, e la risposta cita la chat giusta;
- `me.recall` su una rotta cloud con `cloud_ok` spento risponde come `recall_about_user` di oggi.

## Fase 3: catalogo che si aggiorna da solo. 1–2 giorni

File:
- `tadamoo/scripting/catalog.py` (nuovo): `catalog_stamp`;
- `tadamoo/tools/registry.py`: attributi `listed` e `gone`, e `schemas()` che salta `listed=False`;
- `tadamoo/session.py`: controllo del timbro all'inizio del turno e registrazione degli strumenti nuovi;
- `tadamoo/capstate.py`: la riga `[state]` del catalogo.

Test:
- unità: `schemas()` identica byte per byte prima e dopo l'aggiunta di uno strumento `listed=False`;
- sull'app vera, con una chat aperta, si installa un server MCP da Connettori. Al turno dopo:
  - la riga `[state]` arriva;
  - uno script usa il nuovo strumento;
  - la lista degli strumenti inviata al modello è identica: hash della richiesta nel log del servizio, e quota in cache invariata;
- si toglie il server: la chiamata risponde «tolto».

## Fase 4: A/B. 2–3 giorni di lavoro più il tempo delle prove

File:
- `tests/ab/code_mode/` (nuovo):
  - l'elenco dei compiti scelti con l'utente;
  - lo script unico che gira i bracci uno dopo l'altro attraverso l'API vera del servizio;
  - la pagina HTML di revisione, che lo script apre a fine giro, con il bottone «Pubblica».

Ordine:
1. Qwen in cloud, bracci A e B, 3 prove;
2. se l'utente lo chiede, B' (`ai()`) e B'' (memorie a richiamo);
3. Flash-Next su Basalt con il via dell'utente per la GPU (coda diurna).

Risultato: una tabella per classe e per modello con le metriche di `03_misura.md` §3.4, più le note della persona. L'utente decide il default (domanda 4) e le soglie (domanda 6).

## Fase 5: dieta del prompt (solo dopo l'A/B). 1 giorno

- Quali strumenti passano a freddo, in base all'uso diretto contro quello da script misurato nell'A/B.
- Riga di memoria al posto delle note, se l'A/B dice che regge.
- Misura finale: caratteri della lista degli strumenti e del prompt di sistema prima e dopo, e un giro breve dell'A/B per confermare che la riuscita non scende.

## Riepilogo dei test esistenti da estendere

- `tests/test_cold_tools.py` (`tool_help` per tutti, riga `Python:`);
- i test del registro (`schemas`, `listed`);
- `tests/test_personal_skills_run.py` e `test_personal_skills_session.py`: il runner spostato deve dare gli stessi risultati;
- `tests/test_context_and_memory.py` e `tests/test_memory_relevance.py` per la riga di memoria;
- `serve/tests/test_agent_sessions.py` per gli eventi con `parent`.

I file di test citati esistono; quelli del registro sono da individuare all'inizio della fase 1 **[I]**. Prima di cambiare qualcosa si gira l'intera serie sul branch, e i test che falliscono già su master si segnano a parte.
