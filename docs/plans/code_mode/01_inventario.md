# 1. Inventario: cosa entra oggi nel contesto e cosa lo sostituisce

Per ogni fonte: dove entra oggi (file e funzione), e cosa la sostituisce con Code Mode.

Tre forme di sostituzione:
- **riga fissa**: una riga corta sempre nel prompt, che non cambia durante la chat;
- **su richiesta**: una funzione nello script, la cui definizione completa viene da `tool_help` o dalla funzione stessa;
- **solo script**: non è nell'elenco degli strumenti; si raggiunge solo dallo script e da `tool_help`.

Il prompt di sistema si monta in `tadamoo/stack.py` con `ContextBuilder` (`tadamoo/context.py:450`). L'ordine dei blocchi è `PIN_ORDER` (`context.py:19`), e l'agente riceve `builder.assemble_system_message()` (`stack.py:1150`). **[V]**

## 1.1 Strumenti dell'harness

- **Oggi.** Le definizioni complete vanno nella lista degli strumenti con `ToolRegistry.schemas()` (`tadamoo/tools/registry.py:282`). L'ordine è stabile: STABLE, SESSION, EXTERNAL, e poi per nome. **[V]**
  - Gli strumenti a freddo hanno una riga sola più lo scheletro dello schema (`cold_summary`, `skeleton`, `set_cold` a `registry.py:295`).
  - Li sceglie `cold_tools.apply_cold` (`stack.py:1112-1114`): la lista `BASE` più i `cold_tools` delle skill messe a ColdLoad. **[V]**
- **Con Code Mode.**
  - Gli strumenti di uso frequente, che il modello chiama da solo, restano completi: `read_file`, `edit_file`, `write_file`, `shell_command`, `search_web`, `browse_url`, `run_code`. **[V]** sui nomi, che sono i più usati nell'audit della settimana.
  - Tutti gli strumenti, caldi e freddi, sono anche funzioni dello script, con firma Python generata dallo schema (`02_architettura.md` §3).
  - Quali strumenti passano a freddo dopo l'A/B lo decide la fase 5, con i numeri.
  - Nessuno strumento diventa «solo script» nelle prime fasi: chi oggi lo chiama direttamente deve poterlo fare ancora.

## 1.2 Skill (cartelle SKILL.md)

- **Oggi.**
  - Il catalogo, con un nome e una riga per skill, va nel blocco `active_skills` (`stack.py:909`, `SkillCatalog.format_catalog_prompt` in `tadamoo/skills.py:120`).
  - Il testo intero arriva con `load_skill` (`skills.py:132`).
  - Le skill trovate dall'indice delle capacità arrivano con `find_capability` / `load_capability` (`tadamoo/capabilities.py:728`). **[V]**
- **Con Code Mode.**
  - Il catalogo resta riga fissa: è già una riga per skill e serve a scegliere.
  - Nello script, `skills.load(name)` (che passa per `load_skill`) e `caps.find(query)` (che passa per `find_capability`) sono su richiesta.
  - Le istruzioni di una skill restano testo per il modello: una skill non è una funzione. Una skill che porta strumenti suoi li porta come strumenti, e questi seguono §1.1.

## 1.3 Mod

- **Oggi.** I mod non aggiungono strumenti. **[V]** Agiscono in due modi:
  - aggiungono `context` al messaggio della persona con `prompt.submit` (`tadamoo/session.py:943`);
  - agganciano le chiamate con `tool.call` e `tool.check` dentro `AgentLoop._guarded` (`agent_loop.py:784-896`).
- **Con Code Mode.**
  - Il testo di `prompt.submit` resta com'è: è la persona che lo ha voluto, non un catalogo.
  - Le chiamate dello script passano da `_guarded` e quindi dai mod come le chiamate dirette (§2 di `02_architettura.md`).
  - I mod che si aggiungono o si tolgono cambiano solo il comportamento del cancello, non il catalogo delle funzioni.

## 1.4 Server MCP

- **Oggi**, in due vie. **[V]**
  - Quelli in `cfg.mcp_servers` diventano strumenti veri, uno per tool, di tier EXTERNAL, `untrusted` e `outward` (`mcp_client.py:403` `register_into`; `stack.py:1006-1010`).
  - Quelli dell'indice delle capacità si usano con `find_capability` / `read_capability` / `call_capability` (`capabilities.py:728-740`), che elencano le firme in una riga (`_signature`, `capabilities.py:585`).
- **Con Code Mode.**
  - Gli strumenti della prima via sono funzioni dello script come gli altri.
  - Per la seconda via, lo spazio `mcp.<server>.<tool>(...)` passa per `read_capability` (tool dichiarato read-only) o per `call_capability`.
  - Il cancello vede la stessa chiamata di oggi, con la stessa categoria e lo stesso `outward`: forma **su richiesta**.
  - Le firme le dà `mcp.<server>.help()`, che passa per `read_capability(..., describe=True)` o per l'elenco del server.

## 1.5 Connettori

- **Oggi.** Il blocco `capabilities` (`stack.py:702`, `_capabilities_summary`) contiene:
  - i conteggi dell'albero;
  - un nome e una riga per ogni connettore attivo (skill, plugin, server MCP), entro 600 caratteri (`connectors.model.session_index`). **[V]**
- **Con Code Mode.**
  - Il blocco resta riga fissa: serve a sapere cosa c'è.
  - Nello script, `caps.find(query)` e `caps.list(kind)` sono su richiesta.

## 1.6 Plugin

- **Oggi.** `plugin_runtime.register_tools` registra gli strumenti dei plugin nel registro (`stack.py:1065`, `tadamoo/plugin/__init__.py:175`). **[V]**
- **Con Code Mode.** Sono strumenti, quindi seguono §1.1, con la firma generata dal loro schema.

## 1.7 Note del progetto

- **Oggi.**
  - `retrieved_message` (`stack.py:497`) prende le note con `_notes` (`stack.py:484`): parole, oppure la scelta della sessione tecnica con `memory_rank`.
  - Le mette in coda come messaggio di dati (`ContextBuilder.memory_message`, `context.py:487`).
  - `Session._retrieved` (`session.py:1036`) le manda solo quando il tema cambia, e sostituisce quelle di prima.
  - Gli strumenti `remember`, `recall` e `forget` sono in `memory.py:302-325`.
  - Il database è uno per cartella: `memory/<hash>.db` (`memory.py:74`). **[V]**
- **Con Code Mode.**
  - `notes.search(query)` e `notes.recent(n)` sono su richiesta e passano per `recall`.
  - Al cambio di tema arrivano le note iniettate come oggi oppure una riga sola con il conteggio. È la domanda 2, decisa con l'A/B (`05_freschezza_catalogo.md` §1).

## 1.8 Note di altri progetti

- **Oggi.** Non esiste un accesso alle note di altri progetti: ogni conversazione apre solo il database della propria cartella. **[V]**
  - Il nome del file è un hash della cartella, e il database non salva il percorso. **[V]** (`memory.py:74-82` e la tabella `memories`).
  - Le conversazioni collegate arrivano con `topic.related` (`tadamoo/topic.py:131`, al massimo 3) attraverso `PastIndex`.
- **Con Code Mode**, **solo script** e `tool_help`:
  - `projects.list()` e `projects.notes(project, query)`, con un nuovo strumento di sola lettura `project_notes`;
  - un registro dei progetti (hash → cartella, titolo, numero di note, ultima scrittura), scritto da `MemoryStore` quando scrive (`05_freschezza_catalogo.md` §2).

## 1.9 Memorie personali (lungo e breve termine)

- **Oggi.**
  - `Recall.message` (`personal_memory.py:557`) aggiunge le note sulla persona al messaggio di coda. Rispetta `cloud_ok` e `stays_local`. **[V]**
  - Il blocco `user_profile` è dichiarato in `PIN_ORDER` ma nessuno lo riempie. **[V]** La «scheda nel prompt di sistema» citata nella roadmap non c'è nel codice: c'è il blocco `persona` (`stack.py:1027`, `1082`), che è la personalità dell'assistente.
  - Lo strumento è `recall_about_user` (`personal_memory.py:620`).
- **Con Code Mode.**
  - `me.recall(query, section=None)` è su richiesta e passa per `recall_about_user`, con le stesse regole di `cloud_ok`.
  - Iniezione al cambio di tema o riga sola: è la domanda 2.

## 1.10 Altre sessioni e progetti aperti

- **Oggi.**
  - `session_list` e `session_send` (`tadamoo/session_tools.py:54-57`) vengono date da `Session.enable_peers` (`session.py:733`).
  - `search_past` e `open_past` vengono da `past.py:291-305`.
  - Le note `[harness]` sui piani (`_plans_note`, `session.py:767`) e sui task (`_tasks_note`, `session.py:779`) arrivano solo quando cambiano.
  - Lo stato delle impostazioni arriva come riga `[state]` (`tadamoo/capstate.py`, `agent_loop.py:388`). **[V]**
- **Con Code Mode.**
  - `sessions.list(query)`, `sessions.card(id)`, `sessions.read(id, query)`, `plans.summary()` e `tasks.list()` sono su richiesta e passano per gli strumenti esistenti.
  - Le note `[harness]` restano come oggi: sono già corte e arrivano solo quando qualcosa cambia.

## 1.11 Prompt di sistema fisso

Restano come oggi:
- `self` (`stack.py:1136`);
- `discipline` (`stack.py:1116`, `instruction_blocks(registry.names())`);
- `environment` (`stack.py:945`);
- `project_rules` (`stack.py:881`);
- `operating_rules`, `vault`, `files` e `visuals`.

Si aggiunge un paragrafo su Code Mode al blocco `discipline`: quando usare uno script, come si chiamano le funzioni, che cosa torna. È riga fissa, scritta una volta per conversazione.

## 1.12 Una cosa notata durante la lettura

- La docstring di `cold_tools.py` dice che la lista degli strumenti non cambia durante una conversazione.
- Però `switch_visuals` (`stack.py:955-966`) registra e toglie `page_images` e `show_image` a chat aperta, quindi la lista cambia. **[V]**
- Con Code Mode quel caso si può risolvere come in `05_freschezza_catalogo.md` §3: lo strumento resta nella lista e risponde «spento».
- La decisione resta all'utente. Non è parte di questo piano.
