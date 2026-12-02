# 2. Architettura: lo strumento `run_script`, il cancello, le firme

## 2.1 Lo strumento

Un nuovo strumento, `run_script(code, timeout=None)`, solo in Python. **[V]** Python c'è sempre (`find_runtimes`, `tadamoo/tools/execute.py:51`).

Come gira lo script:
- in un processo suo, come `run_code`;
- dentro un job object che chiude tutto alla fine, allo Stop e allo scadere del tempo (`execute.py:105-197`, `CommandJob`);
- nella cartella `.tadamoo/run/<id>` dello spazio di lavoro.

Lo script importa un modulo generato, `tadamoo_tools`, con:
- una funzione per ogni strumento della conversazione, per esempio `search_web(query: str, max_results: int | None = None) -> str`;
- gli spazi di nomi `mcp`, `caps`, `skills`, `notes`, `projects`, `me`, `sessions`, `plans`, `tasks` (`01_inventario.md`);
- `call(name, **arguments)`: chiama per nome uno strumento aggiunto dopo l'inizio della chat (`05_freschezza_catalogo.md` §3);
- `result(value)`: il valore che torna al modello. Senza `result`, torna quello che lo script ha stampato.

**Protocollo.**
- È quello delle skill personali: righe JSON con il prefisso `@@tadamoo@@` su stdout e la risposta su stdin, una chiamata alla volta (`tadamoo/personal_skills/runner.py:87-108`, `runtime/tadamoo_skill.py:33-44`). **[V]**
- Il ciclo di lettura di `runner.run` si porta in un modulo comune, `tadamoo/scripting/`, usato dalle skill personali e da `run_script`. Due copie dello stesso protocollo non servono.

**Errori di uno strumento.**
- Arrivano allo script come eccezione `ToolError`, con il testo del cancello: rifiutato, negato, argomenti sbagliati con il suggerimento di `tool_help`.
- Lo script può proseguire senza quel risultato.

**Errori dello script.**
- Tornano al modello: l'ultima riga del traceback, la riga dello script e, se l'errore è su una funzione del modulo, la sua firma.
- Servono a correggere in un solo giro (`04_qualita_ab.md` §5).

**Output.**
- Il risultato passa per `AgentLoop._stringify` → `output_filter`, cioè il compattatore. Un risultato grande diventa un file con un riferimento, come oggi per ogni strumento (`agent_loop.py:696`, `context.py:262`). **[V]**

## 2.2 Il cancello: «eredita il livello» senza eccezioni (decisione 2)

**Per le chiamate.**
- Ogni chiamata dello script passa da `AgentLoop._guarded` (`agent_loop.py:784`). È il cancello delle chiamate dirette, nell'ordine di oggi:
  1. argomenti e ruolo;
  2. Rule of Two sulle uscite;
  3. hook;
  4. mod `tool.call` / `tool.check`;
  5. `permissions.evaluate`;
  6. checkpoint;
  7. esecuzione con il limite di tempo;
  8. `two.observe`;
  9. hook dopo la chiamata;
  10. record di audit.
- Il livello è quello della conversazione che chiama lo script: chat, nodo del planner, Telegram, voce. Ogni canale è un processo di sessione avviato con `--permission-mode` (`serve/agent_sessions.py:1275`). **[V]** per le chat. **[I]** per il nodo del planner e per la voce: da verificare in fase 1 che passino dallo stesso `AgentLoop`.
- Le domande alla persona funzionano come per le skill personali: lo script aspetta sulla pipe e il tempo dello strumento non corre (`registry.clock_paused`). **[V]** il meccanismo; **[I]** l'annidamento dei due orologi, da provare.

**Nuovo metodo `AgentLoop.call_from_script(script_id, name, arguments)`.**
- Fa come `run_for_app` (`agent_loop.py:725`): chiama `_execute` con `loop_check=False` e non aggiunge messaggi.
- In più:
  - un solo checkpoint per tutte le modifiche dello script, come `SkillRun.checkpointed` (`hosting.py:39`);
  - gli eventi `tool_start` e `tool_end` con `parent: <id della chiamata run_script>`, per la GUI (§4);
  - il risultato passa per `_screened`. Se viene da fuori (`untrusted`), la conversazione resta segnata come dopo una lettura diretta (`untrusted_since_user`, Rule of Two U), e il risultato finale dello script torna recintato come dato (`_fence_untrusted`).

**Cosa può fare lo script da solo (domanda 1).**
- **Opzione B (consigliata): solo chiamate.**
  - Il processo parte con la guardia di Python già esistente (`tadamoo/sandbox/guard/tadamoo_guard.py`, audit hook su `open`, `os.*`, `subprocess.Popen`), in una modalità che rifiuta:
    - scrittura di file;
    - socket;
    - avvio di programmi.
  - Si può leggere solo il modulo `tadamoo_tools` e la libreria standard.
  - Ogni effetto passa da uno strumento, quindi dal cancello.
  - `run_script` in sé è `EffectClass.PURE` e non ha una categoria di permesso sua: a ogni livello vale quello che varrebbe per le stesse chiamate dirette.
  - Chi vuole codice libero chiama `run_code` dallo script, e `run_code` passa dal cancello come sempre.
  - La guardia è contenimento, non isolamento, come già scritto per `run_code` (`execute.py:1-11`).
- **Opzione A: Python libero.**
  - `run_script` ha la categoria `shell`, come `run_code` (`permissions.py:111`).
  - È più semplice, ma ai livelli `default` e `read_only` chiede una volta per script, anche per una catena di sole letture.

**Cosa non cambia.**
- Il rilevatore di ripetizioni non si applica alle chiamate dello script: un ciclo su 50 elementi è legittimo. Lo stesso fa già `call_tool` per le skill personali (`agent_loop.py:704`).
- Nessun tetto nuovo sul numero di chiamate (regola dell'utente: nessun limite aggiunto). Il limite è il tempo della persona (`OWN_TIME_LIMIT`, `stack.py:61`) e lo Stop.

## 2.3 Firme Python e `tool_help` (decisione 4)

**Firme.**
- Si generano dallo schema JSON già nel registro, con una funzione `python_signature(tool)` in `tadamoo/tools/registry.py`, accanto a `skeleton`:
  - parametri obbligatori prima, gli altri con `= None`;
  - i tipi da `_JSON_TYPES`: `string→str`, `integer→int`, `array→list`, `object→dict`;
  - un `enum` diventa `Literal[...]`;
  - la docstring è la prima frase della descrizione.
- I nomi sono già identificatori validi per gli strumenti MCP (`_TOOL_NAME`, `mcp_client.py:410`). Per gli altri, lo stesso filtro.

**`tool_help`.**
- `registry.describe` (`registry.py:309`) restituisce, oltre a descrizione e schema JSON, una riga `Python: <firma>`.
- Diventa utile per tutti gli strumenti, non solo per quelli freddi. Oggi `tool_help` rifiuta un nome non freddo (`cold_tools.py:47-49`): con Code Mode risponde per ogni strumento.
- Resta un solo strumento di scoperta.

**L'elenco a freddo.** Resta la scoperta, una riga per strumento. Nello script, `tools_list(query="")` dà nome e firma delle funzioni che corrispondono: la stessa scoperta, ma il risultato resta nello script.

**Il modulo `tadamoo_tools`** si scrive nella cartella dello script a ogni avvio, dal registro di quel momento. È sempre attuale e non costa niente al prompt (`05_freschezza_catalogo.md` §3).

## 2.4 Visibilità: il registro delle chiamate

Lo script non deve nascondere il lavoro. Chi guarda vede tutto.

**GUI web, desktop e Android.**
- La card di `run_script` mostra il codice dello script.
- Sotto, una riga per ogni chiamata (nome, la frase per la persona se c'è, esito, tempo), con gli eventi `tool_start` e `tool_end` con `parent`.
- La pagina oggi mostra gli eventi senza parent: va aggiunto il rientro (file del frontend della chat, fase 1).

**Audit.**
- Ogni chiamata dello script ha il suo record `tool_executed`, `permission_denied`… come oggi (`agent_loop.py:688`), con in più `script: <id>`.
- Il record di `run_script` ha:
  - l'hash e un'anteprima del codice;
  - il numero di chiamate;
  - i caratteri dei risultati rimasti fuori dal contesto;
  - i caratteri del risultato finale.

**Telegram e voce.** Una riga di riassunto, per esempio «script: 7 chiamate (search_web ×2, browse_url ×5), 12 s».

**Il testo dello script** si tiene nella cartella della chat (domanda 7). Uno script riuscito può diventare una skill personale con il percorso già esistente (`repeats.hint_after` e l'evento `script_hint`, `stack.py:1176-1180`; `create_skill`).

## 2.5 Cosa non è Code Mode

- Non sostituisce le chiamate dirette: il modello sceglie. Una chiamata sola resta una chiamata.
- Non è un nuovo cancello e non cambia i livelli di permesso.
- Non è legato a un modello. Il paragrafo nel prompt e le firme sono gli stessi per Flash-Next, Qwen, Z.AI e ogni altra rotta. Il formato della chiamata a `run_script` è quello di ogni altro strumento.
