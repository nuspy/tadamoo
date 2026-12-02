# 9B. Righe: Modelli e capacità, Skill, Knowledge, Cloud e privacy, Benchmark, Admin, Loader, Providers, Connettori

Colonne: # | Elemento (id o funzione, file) | Etichetta | Rotta | Posto nuovo | Azione

## Impostazioni > Modelli e capacità (la voce sparisce)

| # | Elemento | Etichetta | Rotta | Posto nuovo | Azione |
|---|---|---|---|---|---|
| B1 | `st-load`, `st-run`, `st-open-loader` (`index.html:1206`, `loader.js`) | `st.load.title`, `ld.open` | `api/loader/status` | – | **Togli**. Era solo un bottone verso il Loader; lo stato si vede già nel Loader. |
| B2 | `models.js` `dirsEditor("st", …)` in `st-models` | `models.js` `t("dirs")` (testi interni `S.en`/`S.it`) | `api/models/dirs` | Modelli > Qwen Loader > Modelli su questo PC | Sposta. Il Loader alla prima volta (`dirsEditor("ld", …)`) **resta**: è la configurazione iniziale. |
| B3 | `st-defmodel` (`models.js:228`) | `models.js` `t("defModel")` | `api/models/default` | come B2 | Sposta |
| B4 | `capabilities.js`, albero con Accendi/Spegni (`api/capabilities/settings` `off`) | `cp.turnon`, `cp.turnoff` | `api/capabilities/settings` | Connettori, sottoscheda del tipo (Skill, Server MCP, Plugin) | **Togli** (doppione D4): lo stesso interruttore c'è già in Connettori. Prima di togliere, controllare che Connettori mostri ogni elemento dell'albero. |
| B5 | `capabilities.js`, Rimuovi e Rileva di nuovo | `cp.on.remove`, `cp.rescan` | `api/capabilities/remove`, `api/capabilities/rescan`, `api/capabilities/move` | Connettori, sottoscheda del tipo | Sposta, se Connettori non li ha già |
| B6 | `capabilities.js`, accesso OAuth dei server MCP | `cp.signin.*`, `cp.signout` | `api/mcp/auth/start`, `api/mcp/auth/signout` | Connettori > Server MCP | Sposta, se Connettori non lo ha già (D4) |
| B7 | `cp-visual` (`capabilities.js:83`) | `cp.visual` | `api/capabilities/settings` (`visual`) | Modelli > Providers > Quale provider usa ogni funzione, riga «Analisi visiva» | Sposta (D17, D19) |
| B8 | `cp-dirs` (`capabilities.js:92`) | `cp.dirs` | `api/capabilities/settings` (`skill_dirs`) | Connettori > Fonti e ricerca online | Sposta |
| B9 | `ma-<app>` (`capabilities.js:111`), app tenute in esecuzione | `ma.set.on` | `api/capabilities/settings` (`apps.on`) | Connettori > App MCP | Sposta |
| B10 | `capabilities.js` `choose(…, "display")` | `ma.set.display` | `api/capabilities/settings` (`apps.display`) | Connettori > App MCP | Sposta |
| B11 | `capabilities.js` `choose(…, "tool_calls")` | `ma.set.calls` | `api/capabilities/settings` (`apps.tool_calls`) | Impostazioni > Permessi > App MCP | Sposta (risposta 8) |
| B12 | `capabilities.js`, fonti interrogate | `cp.on.sources` | `api/capabilities/online` | Connettori > Fonti e ricerca online | Sposta |
| B13 | `capabilities.js`, marketplace di plugin | `cp.on.market` | `api/capabilities/online` (`marketplaces`) | come B12 | Sposta |
| B14 | `capabilities.js` `numberField(T("cp.on.min"))` | `cp.on.min` | `api/capabilities/online` (`min_score`) | come B12 | Sposta |
| B15 | `capabilities.js`, pesi del punteggio | `cp.on.weights` | `api/capabilities/online` | come B12 | Sposta |
| B16 | `capabilities.js`, installa da solo il migliore | `cp.on.auto` | `api/capabilities/online` (`auto_install`) | come B12 | Sposta |
| B17 | `capabilities.js`, richieste di installazione | `cp.rq.title`, `cp.rq.install`, `cp.rq.reject` | `api/capabilities/requests/approve`, `api/capabilities/requests/reject` | come B12 | Sposta |
| B18 | `capabilities.js`, installate da TaDaMoo | `cp.on.installed` | `api/capabilities/remove` | come B12 | Sposta |
| B19 | `im-path`, `im-server` e Verifica, Importa (`imported.js`) | `im.f.server`, `im.verify`, `im.imp.go` | `api/import` | Connettori > Importati | Sposta (`st-imp`) |
| B20 | `imported.js`, Reimporta ed Elimina la copia | `im.reimport`, `im.delete` | `api/import/…`, `api/import/mcp/enable` | Connettori > Importati | Sposta. Il pulsante «Importa piano» della scheda Piani resta. |

## Impostazioni > Skill (la voce sparisce)

| # | Elemento | Etichetta | Rotta | Posto nuovo | Azione |
|---|---|---|---|---|---|
| B21 | `sk-address-<fonte>` e Installa (`skills.js`) | `sk.*` | `api/skills/plan`, `api/skills/install`, `api/skills/job` | Connettori > Skill | Sposta (`sk-section`). `/install-skill` continua ad aprire lo stesso componente. |
| B22 | `skills.js`, Carica (HotLoad/ColdLoad), Accendi/Spegni | `sk.*` | `api/skills/load` | Connettori > Skill | Sposta |
| B23 | `skills.js`, Aggiorna, Rimuovi, Scarta | `sk.*` | `api/skills/update/plan`, `api/skills/update/apply`, `api/skills/remove`, `api/skills/discard` | Connettori > Skill | Sposta |
| B24 | `skills.js`, modelli delle skill | `sk.*` | `api/skills/models`, `api/skills/models/check` | Connettori > Skill | Sposta |

## Impostazioni > Knowledge (la voce sparisce)

| # | Elemento | Etichetta | Rotta | Posto nuovo | Azione |
|---|---|---|---|---|---|
| B25 | `rgset-device`, `rgset-flagged`, python di Docling (`ragsettings.js` `settingsBlock`) | `rg.set.device`, `rg.set.flagged` | `api/rag/settings` (`docling_device`, `flagged`) | Conoscenza > Impostazioni generali > Lettura | Sposta. `sub.knowledge` non serve più. |
| B26 | `ragsettings.js` `semanticBlock`: accesa, riordino, `rgset-sem-model`, `-weight`, `-cos`, `-rr`, `-idle`, `-dir` | `rg.sem.on`, `rg.sem.rerank`, `rg.sem.model`, `rg.sem.weight`, `rg.sem.mincos`, `rg.sem.minrr`, `rg.sem.idle`, `rg.sem.dir` | `api/rag/settings` (`embed_model`, `lexical_weight`, `min_cosine`, `min_rerank`, `idle_s`, `embed_models_dir`) | Conoscenza > Impostazioni generali > Ricerca semantica | Sposta |
| B27 | ambiente degli embedding: installa, controlla, prova | `rg.sem.env.install`, `rg.sem.env.probe`, `rg.sem.test` | `api/rag/embedding/env/install`, `api/rag/embedding/env/probe`, `api/rag/embedding/test` | come B26 | Sposta |
| B28 | `ri-path`, `ri-dpath`, MinIO (`ragimages.js` `block`) | `ri.*` | `api/rag/images…` | Conoscenza > Impostazioni generali > Immagini | Sposta |
| B29 | `ragpostgres.js` `block`: installa, avvia, ferma | `rpg.*` | `api/rag/postgres…` | Conoscenza > Impostazioni generali > PostgreSQL | Sposta |

## Impostazioni > Cloud e privacy (la voce sparisce)

Un solo modulo, `plans.js:1589`, sezione `st-planner`, rotta `api/planner/settings`. Va in Piani > Filtro nel cloud degli eventi.

| # | Campo | Etichetta | Posto nuovo | Azione |
|---|---|---|---|---|
| B31 | `cloud_triage` | `pl.set.cloud` | Piani > Filtro nel cloud | Sposta |
| B32 | `jev_key` | `pl.set.key.field` | Modelli > Providers, provider Jev | **[P] doppione D12**. Se è la stessa voce del deposito: **Togli** qui e lascia «Chiave in Providers» in sola lettura. Altrimenti Sposta con il modulo. |
| B33 | `threshold` | `pl.set.threshold` | Piani > Filtro nel cloud | Sposta |
| B34 | `gate_mode` | `pl.set.gate` | come B33 | Sposta |
| B35 | `cloud_timeout` | `pl.set.timeout` | come B33 | Sposta |
| B36 | `chunk` | `pl.set.chunk` | come B33 | Sposta |
| B37 | `pseudonymize` | `pl.set.pseudo` | come B33 | Sposta |
| B38 | `fields` | `pl.set.fields` | come B33 | Sposta |
| B39 | `auto_apply` | `pl.set.auto` | come B33 | Sposta |
| B40 | `pump` | `pl.set.pump` | come B33 | Sposta |
| B41 | `sources` | `pl.set.sources` | come B33 | Sposta |

## Benchmark e Admin

| # | Elemento | Etichetta | Rotta | Posto nuovo | Azione |
|---|---|---|---|---|---|
| B42 | `bn-section`, `bn-power` e le prove (`bench.js`) | `bn.title`, `bn.power.label` | `api/bench…` | Modelli > Benchmark (nuova sottoscheda) | Sposta. Etichetta della scheda: `sub.benchmarks`. |
| B43 | `admin.js`, blocco Modelli | `adm.dl.title` | – (apre il download in Modelli) | – | **Togli** (D8). Resta il bottone `vl-download` in Modelli. |
| B44 | `admin.js`, blocco Basalt (il motore) | `adm.engine.title` | `api/admin/engine` | Modelli > Qwen Loader > Motore | Sposta (D29) |

## Modelli > Qwen Loader

| # | Elemento | Etichetta | Rotta | Posto nuovo | Azione |
|---|---|---|---|---|---|
| B45 | campo `server.port` (`loader.js:40`) | `f.server.port` | `api/loader/plan`, `api/loader/load` (`server.port`) | Impostazioni > Rete e accesso > Ascolto del server | **Sola lettura** «Cambia in Rete e accesso» (D1) |
| B46 | campo `server.reasoning-effort` (`loader.js:47`) | `f.server.reasoning-effort` | `api/loader/load` | Resta nel Loader | **Resta** (risposta 5) |
| B47 | `ld-len-limit` (`loader.js:362`) | `ln.set.limit` | `api/loader/length` | Resta nel Loader | **Resta**, per lo stesso principio della risposta 5: un modello locale si regola dove si carica. Va confermato con l'utente, perché la risposta 5 parla solo del ragionamento. |
| B48 | `ld-cs-on`, `ld-cs-value`, `ld-cs-save`, `ld-cs-clear` (`loader.js:117-146`) | `cs.on`, `cs.value`, `cs.save`, `cs.clear` | `api/control-secret` | Impostazioni > Rete e accesso > Segreto per le modifiche | Sposta (D28) |
| B49 | «Ripristina Machine Default» (`loader.js`) | `ld.machine` | `api/loader/…` | Resta | **Resta** con lo stesso nome (risposta 9) |
| B50 | gli altri campi di `FIELDS` (`loader.js:8-60`) e i profili | `ld.g.*`, `ld.profile.*` | `api/loader/*` | Resta | Resta |

## Modelli > Providers e Connettori

| # | Elemento | Etichetta | Rotta | Posto nuovo | Azione |
|---|---|---|---|---|---|
| B30 | `providers.js` `functionsTable()` | `pv.functions` | `api/llm/assign` | Resta. Riceve la riga «Analisi visiva» (B7). | Resta |
| B51 | `pv-level` (`providers.js`) | `pv.f.level` | `api/llm/providers` | Resta per i provider cloud | **Togli per i provider locali** (risposta 5). Il campo si nasconde quando il tipo è locale. |
| B52 | `pv-reply`, `pv-profile` (`providers.js`) | `pv.f.reply`, `pv.f.profile` | `api/llm/providers` | Resta | Resta. Per i provider locali vale la nota di B47. |
| B53 | Connettori, sottoscheda `providers` (`connectors.js:8`) | `cx.sub.providers` | `api/connectors/providers` | Connettori > Fonti e ricerca online | **Rinomina** l'etichetta (D22). La chiave interna `providers` può restare. |
| B54 | Connettori, interruttore di ogni elemento (`connectors.js`) | `cx.*` | `api/capabilities/settings` (`off`) | Resta | Resta: diventa l'unico posto (B4). |

Questo file conta **54 righe**.
