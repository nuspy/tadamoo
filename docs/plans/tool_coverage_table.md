# Ogni funzione ha il suo strumento? Tabella (20 dicembre 2026)

Come è fatta: gli 88 gruppi di rotte del server (`/api/<gruppo>` in `serve/handler.py`) confrontati con gli strumenti
dell'agente, per nome e per chiamate dal codice dell'agente. Il confronto automatico è grossolano; lo smistamento qui
sotto è la mia proposta, riga per riga, e la colonna «visto nel codice» dice se l'ho controllato aprendo il codice o se
è solo il confronto per nome. La decisione su ogni riga è tua.

## Il modello lo sa già fare

| Funzione | Strumenti |
|---|---|
| File, codice, shell | `read_file`, `write_file`, `edit_file`, `search_code`, `shell_command`, `run_code` |
| Piani | 22 strumenti `plan_*` |
| Compiti | `task_add`, `task_update`, `task_close` e gli altri `task_*` |
| Archivi di conoscenza | 12 strumenti `knowledge_*` |
| Memorie su di te e note di progetto | `remember`, `recall_about_user`, `forget`, `project_notes` |
| Conversazioni passate | `search_past`, `open_past` |
| Allegati | `list_attachments`, `read_attachment`, `query_attachment`, `search_attachment`, `transcribe_attachment` |
| Documenti Office e PDF | `docx_*`, `xlsx_*`, `pptx_*`, `pdf_*`, `read_document` |
| Browser e controllo del computer | `browser_*`, `computer_*` (se accesi) |
| Capacità e server MCP | `find_capability`, `load_capability`, `call_capability`, `mcp_*` |
| Altre conversazioni e cron | `session_*`, `cron_*` (dopo l'accensione del gruppo) |
| Modello locale | `local_models`, `switch_local_model` |
| Voce | `voice_say`, `voice_status`, `voice_transcribe`, `voice_language`, `voice_help` |
| Telefono | `phone_*`, `contact_find` (solo con il telefono acceso) |
| Dark web, wiki, agenti esterni, pagamenti | i loro strumenti, ognuno dietro la sua impostazione |
| Immagini e video | `generate_image`, `generate_video`, `modify_video`, `enhance_video`, `analyze_image` |
| Skill e mod | `create_skill`, `load_skill`, `make_mod`, `turn_on_mod` |

## Manca uno strumento, e secondo me serve

Le tue scelte del 20 dicembre: sì a contatti, lezioni, Telegram, esportazione, connettori e routine; no a consumi e
stato della macchina. I sì sono costruiti: `contacts_add`, `contacts_update`, `contacts_remove`, `contact_find` anche
a telefono spento; `lessons_list`, `lesson_add`; `telegram_send` (solo alla tua chat); `export_conversation`;
`connectors_list`, `connector_info`, `connector_install`, `connector_uninstall`, `connector_enable`,
`connector_updates`; `cron_runs`. La tabella sotto resta com'era prima delle scelte.

| Funzione | Che cosa manca | Visto nel codice |
|---|---|---|
| Contatti | aggiungere e cambiare un contatto; cercarne uno anche a telefono spento | sì: esiste solo `contact_find`, registrato con il telefono |
| Consumi e costi | «quanto ho speso oggi», «quale modello ha risposto di più»: nessuno strumento legge `llm_usage_log.jsonl` | sì |
| Lezioni | leggere le lezioni di un progetto e aggiungerne una a richiesta tua («ricordati che qui…») | solo per nome |
| Canali di messaggi (Telegram) | mandarti un messaggio su Telegram quando un lavoro lungo finisce | solo per nome |
| Esportazione | salvare la conversazione o una risposta in un formato (Word, PDF) a richiesta | solo per nome: c'è `publish_output_file`, non l'esportazione della conversazione |
| Stato della macchina | VRAM, processi, motore: «quanta memoria è libera», «cosa sta girando» | solo per nome: `self_status` dice lo stato della conversazione, non della macchina |
| Connettori | 21 rotte (account, posta, calendario): da capire quali azioni passano già come capacità e quali no | no: da guardare prima di decidere |
| Routine | elenco e storico delle esecuzioni (le rotte sono chiamate dal codice, ma non c'è uno strumento per chiederle) | solo per nome |

## Restano tue, senza strumento

| Funzione | Perché |
|---|---|
| Portafoglio, autenticatore, chiavi del server, segreto di controllo, chiavi A2A, accesso ai server MCP | segreti: il modello non li legge e non li cambia |
| Livello di permesso, controlli di fine risposta, analisi della richiesta, sessione tecnica su fornitori esterni, usi della sessione tecnica | sono i limiti del modello: non può cambiarseli |
| Fornitori e modelli per funzione | scelta tua (deciso il 20 dicembre: nessun modello cambia da solo) |
| Setup, procedura guidata, importazione, registrazione, rete, accesso remoto | amministrazione dell'installazione |
| Benchmark, Canary | usano la GPU o provano la sicurezza: partono da te |
| Scaricare un modello | decine di GB e dove metterli: da te |

## Non sono funzioni per il modello

Registro delle richieste, monitor, `health`, conteggio dei token, prezzi, API compatibili (`/api/v1`, `llamacpp`,
`extra`), azzeramento dei totali, proprietari dei file, pagina del terminale: sono superficie del server o strumenti di
diagnosi tuoi.

## Che cosa fare con questa tabella

Per ogni riga di «Manca uno strumento» che approvi, la strada è quella dell'auto-sviluppo: il limite entra nell'elenco,
lo studio scrive la proposta, tu la leggi e decidi. La prima è già pronta come prova: `contacts_add`.
