# 5. Informazioni fresche senza aggiornamenti periodici, e catalogo che si aggiorna da solo

## 5.1 Interrogare dal vivo invece di iniettare (D)

La richiesta dell'utente: memorie, altri progetti e sessioni aperte raggiungibili quando servono, leggendo gli archivi veri, invece di un aggiornamento a orario e di un'iniezione.

**Risposta.** Sì, per quasi tutto. Le funzioni dello script leggono gli archivi veri nel momento della chiamata:

| Funzione | Strumento sotto | Archivio letto | Serve una cache? |
|---|---|---|---|
| `notes.search`, `notes.recent` | `recall` | SQLite della cartella `memory/<hash>.db` | No |
| `projects.list`, `projects.notes` | nuovo `project_notes` (sola lettura) | gli altri `memory/*.db` | Sì: un registro dei progetti (§5.2) |
| `me.recall` | `recall_about_user` | file cifrato di `personal-memory` | Una cache in memoria del processo, legata al file |
| `sessions.list`, `sessions.card` | `session_list` | il server (`OrchestrationClient.peers`) | Le schede sono già una cache del server (`PastIndex.cards`) |
| `sessions.read`, `past.search` | `open_past`, `search_past` | `memory/past.db` (`PastIndex`) | È già un indice |
| `plans.summary`, `tasks.list` | strumenti del planner e dei task | il server e il registro dei task | No |

Le regole di oggi restano dentro gli strumenti, non nello script:
- `cloud_ok` per le memorie personali (`personal_memory.py:561`);
- `local` per `search_past`;
- le conversazioni private escluse dall'indice (`serve/agent_sessions.py:2014`). **[V]**

**Iniettato o richiamato (domanda 2).**
- Il richiamo puro rischia che un modello debole non chieda le note che servono. L'iniezione di oggi rischia note fuori tema e prompt più grandi.
- Proposta da provare nell'A/B (braccio B''): al cambio di tema, al posto delle note, una riga in coda. Per esempio: «[memory] su questo tema: 9 note del progetto, 3 su di te, 2 conversazioni (notes.search, me.recall, past.search)».
- Variante intermedia: le 1–2 note con il punteggio più alto restano iniettate, il resto si richiama.
- La riga sta nello stesso messaggio `memories` che oggi si sostituisce al cambio di tema (`session.py:1043-1050`), quindi non si accumula.
- Decide l'utente con i numeri: riuscita della classe 3 e token per richiesta.

## 5.2 Dove serve ancora un indice, e come resta attuale

Nessun aggiornamento a orario. Ogni indice si aggiorna in uno di due modi:
- **evento alla scrittura**: chi scrive aggiorna l'indice nello stesso momento;
- **timbro di versione**: chi legge confronta il timbro e ricostruisce solo se è cambiato.

**Registro dei progetti** (nuovo, `memory/projects.json`).
- Il database delle note non salva la cartella (`memory.py:74-82`). **[V]** Per elencare gli altri progetti serve una mappa: hash → cartella, nome, numero di note, ultima scrittura.
- Lo aggiorna `MemoryStore` a ogni `add` e a ogni `forget`. È un evento alla scrittura, scritto in modo atomico, con un file temporaneo e la rinomina.
- Le chat in `chat-workspace/<id>` vi compaiono con il titolo della chat.
- Chi legge apre il database dell'altro progetto in sola lettura (`mode=ro` di SQLite), solo quando la funzione è chiamata.

**Memorie personali.** Il file è cifrato. Si decifra quando serve, e il processo tiene la copia finché il timbro (mtime e dimensione del file) non cambia. La pagina Memories scrive lo stesso file, quindi la conversazione vede una modifica alla chiamata dopo.

**Indice delle conversazioni passate** (`PastIndex`, `memory/past.db`).
- Lo scrive il server quando una conversazione si salva (`agent_sessions.py:2004-2025`, `handler.py:4001`). **[V]** Esattamente in quale momento: **[I]**.
- Le schede delle sessioni le fa una chiamata al modello, quindi si tengono come cache. Il campo `covers` dice fino a quando valgono (`past.py:139-174`).
- Con Code Mode una scheda vecchia non si rifà a orario. Quando qualcuno la chiede, `sessions.card` risponde con quella che c'è, la sua data e i messaggi arrivati dopo. Rifarla resta il lavoro di oggi del server.

**Indice delle capacità** (`capabilities/index.json`). Lo riscrive `CapabilityIndex.refresh` (`capabilities.py:390`) quando si installa, si toglie o si accende qualcosa. Il suo timbro è la mtime del file (§5.3).

## 5.3 Catalogo delle funzioni che si aggiorna da solo (E)

**Da dove arrivano i cambiamenti** **[V]** salvo dove indicato:
- **Skill**: `CapabilityIndex.refresh` riscrive `index.json` e `skills.md` (`capabilities.py:411-414`). La scelta HotLoad o ColdLoad sta in `skills/choices.json` (`cold_tools.py:21`).
- **Server MCP**:
  - dell'indice: come le skill;
  - di una conversazione: la notifica del server mette `tools_changed` (`mcp_client.py:498`, `713`), e `Server.tools` rilegge l'elenco (`stack.py:670-674`).
- **Plugin**: si registrano all'avvio (`stack.py:1065`), dalla cartella delle capacità.
- **Mod**: non portano funzioni (`01_inventario.md` §1.3). Il loro elenco cambia solo il cancello, che li legge già a ogni chiamata (`self.mods.wants`). **[V]**
- **Connettori**: sono la vista di skill, plugin e server MCP (`connectors.inventory.build`), quindi seguono loro.
- **Skill personali**: cartella `personal-skills`, scritta da `create_skill` e dalla GUI.
- **Note dei progetti**: il registro dei progetti di §5.2.

**Un timbro solo.**
- `catalog_stamp()` in un nuovo `tadamoo/scripting/catalog.py`.
- È un hash di: mtime di `capabilities/index.json`, di `skills/choices.json`, della cartella `personal-skills`, della cartella dei plugin e di `memory/projects.json`, più i `tools_changed` dei server MCP aperti.
- Costa qualche `stat`. Si calcola a ogni avvio di uno script e all'inizio di ogni turno.
- Non servono watcher di file né thread. **[I]**: le skill copiate a mano in una cartella non toccano `index.json` finché qualcuno non fa `refresh`. Se l'utente vuole che si vedano subito, il timbro include anche la mtime delle cartelle delle skill (`settings()["skill_dirs"]`).

**Come si rigenera.**
- Il modulo `tadamoo_tools` dello script si scrive a ogni `run_script` dal registro in quel momento. Non c'è niente da tenere aggiornato fuori dal registro.
- Quando il timbro cambia, all'inizio del turno la conversazione:
  1. rilegge l'indice delle capacità (`index.refresh(rescan=False)`);
  2. registra gli strumenti nuovi dei plugin e dei server MCP della conversazione con un attributo nuovo, `listed=False`;
  3. segna come `gone` gli strumenti tolti.

**La regola della cache del prompt** (docstring di `cold_tools.py`): la lista degli strumenti non cambia durante una conversazione.
- `ToolRegistry.schemas()` salta gli strumenti con `listed=False`. La lista inviata al modello resta identica dal primo all'ultimo turno, e la cache del prefisso non si rompe.
- Uno strumento con `listed=False` si usa:
  - dallo script, con la sua funzione nel modulo o con `call(name, ...)`;
  - con `tool_help`, che dà firma e definizione.
- Uno strumento tolto resta nella lista fino alla fine della conversazione. Una chiamata, diretta o da script, risponde «tolto da <fonte> alle <ora>». Il cancello non lo esegue.
- Il modello lo sa da una riga `[state]` in coda, con lo stesso meccanismo di `capstate.py` (`agent_loop.py:388`). Per esempio: «[state] catalogo: aggiunti weather.forecast, weather.alerts; tolto pdf_tools (tool_help per le firme)». La riga sta in coda, non nel prefisso.
- Dalla conversazione dopo, gli strumenti nuovi sono nella lista normale, caldi o freddi secondo la scelta della persona.

**Note dei progetti che crescono.** Non cambiano le funzioni, cambiano i dati. `projects.list()` legge il registro al momento, quindi nessuna riga `[state]`: il dato è sempre quello vero.
