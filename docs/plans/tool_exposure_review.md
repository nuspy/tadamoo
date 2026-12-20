# Come gli strumenti vengono mostrati al modello: misure e proposta (20 dicembre 2026)

Stato: scelto da te il modo A (uno strumento che chiama per nome). Costruito, misurato con il modello locale e acceso in
partenza per le conversazioni del server. Resta la tabella delle funzioni senza strumento (`tool_coverage_table.md`).

## La richiesta, messa in ordine

1. All'inizio il modello riceve per intero solo gli strumenti di uso frequente.
2. Di tutti gli altri riceve un elenco: nome e una riga di spiegazione. L'elenco è costruito dal registro in esecuzione,
   quindi è sempre quello vero di quella conversazione.
3. Quando gliene serve uno, il modello ne chiede la definizione completa e poi lo usa.
4. Quali sono «di uso frequente» lo decidono i conteggi delle chiamate vere, non un'idea a priori.
5. Una revisione a parte controlla che ogni funzione di TaDaMoo che il modello dovrebbe poter usare abbia uno strumento,
   e che ogni strumento arrivi davvero al modello.

## Che cosa c'è già

- **Strumenti freddi** (`tadamoo/cold_tools.py`): uno strumento freddo è elencato con la prima frase e lo scheletro dei
  parametri; `tool_help` dà la definizione intera. Oggi sono freddi 12 strumenti su 155. La scelta è per abilità
  (HotLoad o ColdLoad, in Impostazioni > Skills).
- **Indice delle capacità** (`tadamoo/capabilities.py`): `find_capability` cerca tra skill, server MCP e voci proprie;
  `load_capability` accende un gruppo per il resto della conversazione (oggi solo i messaggi tra conversazioni e i
  cron); `call_capability` chiama uno strumento di un server per nome.
- **Strumenti legati a un'impostazione**: telefono, dark web, wiki, pagamenti, server MCP e altri compaiono solo quando la
  loro funzione è accesa.

## Misure

Una conversazione vera, catturata con un fornitore finto locale; i conteggi d'uso vengono dai registri `audit.jsonl`
degli ultimi 45 giorni (34 cartelle di lavoro, 16.514 chiamate).

| | |
|---|---|
| Strumenti mandati a ogni chiamata | 155, circa 136.000 caratteri (39.000 token), l'88% della richiesta |
| Freddi oggi | 12 (6.600 caratteri) |
| Strumenti diversi usati in 45 giorni | 102 |
| I 15 più usati | l'86% delle chiamate |
| I 25 più usati | il 93% |
| I 40 più usati | il 97% |
| Offerti e mai chiamati in 45 giorni | 65 su 155 (56.000 caratteri) |

I più usati, in ordine: `shell_command`, `read_file`, `run_code`, `edit_file`, `computer_click`, `search_code`,
`write_file`, `computer_screenshot`, `browse_url`, `search_web`, `analyze_image`, `computer_ui_tree`, `write_long`,
`todo_write`, `computer_key`.

Quanto si risparmia, tenendo interi i 25 più usati:

| Come sono mostrati gli altri | Caratteri a chiamata | Rispetto a oggi |
|---|---|---|
| Come oggi | 136.000 | |
| Freddi come oggi (prima frase e scheletro dei parametri) | 89.000 | −35% |
| Una riga in un elenco, senza scheletro | 45.000 | −67% |

## Precisazione sul costo

I 155 strumenti non vengono riletti a ogni chiamata: fanno parte dell'inizio del prompt della conversazione, che viene
letto una volta e poi resta in cache (misurato sul cloud: dalla seconda chiamata arrivano dalla cache; sul motore locale
è il comportamento previsto, non misurato qui). Il costo che resta è lo spazio: circa 39.000 token della finestra, per
tutta la conversazione, e la compattazione non li toglie.

## La scelta fatta

Il modo «freddo» di oggi risparmia poco, perché lo scheletro dei parametri resta in ogni chiamata. Per arrivare al −67%
gli strumenti rari devono uscire dalle definizioni e stare in un elenco. Ci sono due modi per poi usarli.

- **A. Un solo strumento che li chiama per nome** (`use_tool(nome, argomenti)`, dopo `tool_help(nome)`). L'elenco delle
  definizioni non cambia mai durante la conversazione, quindi la cache del prompt resta. Il controllo degli argomenti lo
  fa il registro, che già rifiuta una chiamata sbagliata e dice di chiedere `tool_help`. È il modo in cui già si chiamano
  gli strumenti dei server MCP. Costo: una chiamata in più la prima volta che serve uno strumento raro.
- **B. Accensione del gruppo** (`load_capability`, come oggi per i cron). Dopo l'accensione gli strumenti sono normali.
  Costo: l'elenco delle definizioni cambia e il prompt viene riletto da capo una volta.

Consiglio: A per gli strumenti singoli, B solo per i gruppi che si usano a raffiche (controllo del computer, browser):
lì una rilettura costa meno di decine di chiamate indirette.

## Costruito (20 dicembre)

- Opzione «Definisci solo gli strumenti usati spesso; elenca gli altri» nelle impostazioni della chat (gruppo «Strumenti
  rari»); `--frequent-tools` per una conversazione; codice in `tadamoo/tool_list.py`.
- Conteggio d'uso: ogni chiamata eseguita viene contata nel file `tools/usage.json` della cartella dati; la prima volta
  il conteggio parte dai registri `audit.jsonl` degli ultimi 45 giorni.
- Restano definiti i 25 strumenti più chiamati, più `tool_help`, `use_tool`, `find_capability`, `ask_user`. Tutti gli
  altri sono un blocco del prompt («Your other tools»), una riga ciascuno.
- `use_tool(nome, argomenti)`: l'harness la legge come chiamata dello strumento nominato, quindi permessi, registro,
  tempo massimo e risultato sono i suoi. Gli argomenti sono una stringa JSON, che ogni modello sa scrivere.
- Visto su un server di prova: ciò che una conversazione manda scende da 155.544 a 62.054 caratteri (29 strumenti
  definiti, 127 in elenco). Con Qwen 3.8 Flash una richiesta vera ha usato due strumenti dell'elenco dopo `tool_help`,
  chiamandoli direttamente per nome; il prompt è sceso da circa 39.000 a 15.500 token.
- Non fatto: la misura con il modello locale, che decide se accenderla come predefinita.

## Misura con il modello locale (21 dicembre)

Server di prova con il motore vero, modello di tutti i giorni (Qwen4-35B-A3B-heretic22, GPU a 600 W), cartella dati
pulita per ognuno dei due giri. Undici richieste in quattro serie (dati, codice, parole, strumenti rari), una volta con
tutti gli strumenti definiti e una con solo i frequenti. Un giro per parte: è un confronto di sviluppo, non una prova.

| | Tutti definiti | Solo i frequenti |
|---|---|---|
| Richieste finite con la risposta giusta | 11 su 11 | 11 su 11 |
| Tempo totale | 63,5 s | 49,7 s |
| Chiamate di strumenti | 17 | 24 |
| Primo token al primo messaggio di una conversazione | da 4,5 a 5,5 s | da 4,3 a 4,7 s |

- I tre strumenti rari della prova (`task_add`, `local_models`, `remember`) sono stati trovati e usati. Il modello locale
  chiede `tool_help` e poi chiama lo strumento direttamente per nome; `use_tool` resta l'altra strada.
- Le differenze di tempo e di numero di chiamate stanno dentro ciò che cambia da un giro all'altro con questo modello:
  la misura dice che non peggiora, non che è più veloce.
- Un primo giro era falsato: le note e i compiti salvati dal giro precedente nella stessa cartella dati tornavano come
  memoria e facevano fare al modello lavoro in più. Rifatto su una cartella dati pulita.

Per questo l'opzione ora è **accesa in partenza** per le conversazioni del server; si spegne dalla stessa casella.

## Piano proposto

1. **Conteggio d'uso vivo.** Una tabella per strumento (chiamate, conversazioni, ultimo uso), aggiornata dal registro
   delle chiamate; quella di oggi è una lettura fatta a mano.
2. **Insieme di partenza.** Interi: gli strumenti sopra una soglia d'uso (i 25 di oggi coprono il 93%), più quelli che
   servono a trovare gli altri (`tool_help`, `find_capability`, `ask_user`). Fisso per la durata di una conversazione.
3. **Elenco dinamico.** Tutti gli altri strumenti registrati in quella conversazione, una riga ciascuno, raggruppati
   per famiglia.
4. **Chiamata per nome** (modo A) e accensione dei gruppi a raffica (modo B).
5. **Prova.** Stessa serie di richieste di `harness_efficiency_review.md`, prima e dopo, con il modello locale: token
   per chiamata, tempo, e soprattutto quante volte il modello non trova lo strumento che gli serve.
6. **Revisione delle funzioni** (sezione sotto), che dice anche quali strumenti mancano del tutto.

Rischio principale: un modello che non vede la definizione può non pensare allo strumento. Va misurato al punto 5, non
supposto; la riga dell'elenco è ciò che lo deve far venire in mente.

## Revisione «ogni funzione ha il suo strumento?»: primo giro

Due controlli fatti in automatico, da rifinire a mano.

- **Strumenti registrati nei sorgenti e non dati alla conversazione catturata: 35.** Tutti dietro un'impostazione o
  un'accensione: cron (7), telefono (6), dark web (5), server MCP (3), conversazioni (3), wiki (3), agenti esterni (2),
  immagini (2), e quattro singoli. Nessuno risulta registrato e mai raggiungibile.
- **Funzioni del server senza strumento.** Su 88 gruppi di rotte del server, 46 non hanno uno strumento con un nome che
  corrisponde né una chiamata dal codice dell'agente. I più grossi: connettori (47 rotte), benchmark, impostazioni,
  memorie, lezioni, portafoglio, Telegram, consumi, monitor, esportazione e importazione, rete, accesso remoto, skill
  personali. Il confronto è per nome, quindi è grossolano: «contatti» risulta coperto perché c'è lo strumento che legge,
  mentre quello che aggiunge manca.

La tabella riga per riga, con la mia proposta di smistamento, è in `tool_coverage_table.md`.

Il dubbio è fondato: molte funzioni di TaDaMoo il modello non le può usare. Non tutte devono diventare strumenti (chiavi,
portafoglio, segreti restano tuoi). Il lavoro vero è una tabella: funzione, strumento che la copre oppure nessuno, e la
tua decisione se il modello la debba avere.
