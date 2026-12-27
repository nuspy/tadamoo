# Sessioni tecniche, compattazione e «Lavora fino in fondo»: che cosa è cambiato

Stato al 27 dicembre 2026. Ramo locale `claude/job-length-target`, sopra `22e369d`, non pubblicato. Qui tutto è provato con modelli
finti: nessun modello reale e nessuna GPU. Sul portatile (4090, Strata) è stato provato lo stato di prima dell'unione: i 257 test
esistenti passano su Windows e un compito breve funziona con l'interruttore acceso e spento; le prove sui testi lunghi e sullo Stop
del Target Loop erano in corso. Dove una cosa non è fatta, o è fatta in un altro ramo, è scritto.

## 1. Dove sta il lavoro

| Dove | Che cosa contiene | Stato |
|---|---|---|
| Questo ramo | lunghezza dichiarata, difetti di Target Loop e Risposta lunga, compattazione, registro del lavoro, run in background, rimandi finché c'è progresso, diagnosi dei fallimenti che si ripetono, domande dell'agente che non richiedono la persona | fatto, test verdi |
| Ramo `fix/technical-session-and-completion` (altra sessione, 2 commit) | sessione tecnica in cloud (`tadamoo/llm/technical.py`), i sette difetti di «Lavora fino in fondo» | **unito qui** (commit `merge:`) |
| Nessuno | un solo controllo di fine giro al posto della catena, contratto scritto solo quando serve, pannello unico al posto dei due pulsanti, rimozione del Target Loop come funzione a parte | non fatto (sezione 6) |

L'unione ha avuto un solo conflitto, in `_summarizer` di `tadamoo/stack.py`, risolto tenendo la finestra della sessione anche in cloud.

## 2. Riassunto delle correzioni

| Difetto | Correzione | Dove | Test |
|---|---|---|---|
| Una lunghezza dichiarata non era tenuta | una funzione esplicita decide; le parti corte vengono allungate; fuori misura non è mai «finito» | `tadamoo/job/length.py`, `longform.py`, `session.py` | `test_job_length.py` |
| Testo fermato per parti corte dato come finale | chiude `incomplete` con il motivo | `session.py` | `test_job_length.py` |
| Lunghezza dichiarata sotto la capacità lasciata al modello (il «3000 parole» senza effetto) | la scrive l'harness in una parte e la tiene | `session.py` | `test_longform_fixes.py` |
| Lunghezza fissa attiva su «grazie» | un messaggio di poche parole che non nomina un testo non fa scrivere nulla | `longform.py`, `session.py` | `test_longform_fixes.py` |
| Errore del modello a metà testo senza nuovo tentativo | nuovi tentativi dopo 2, 5, 15, 30, 60 s per i guasti che l'attesa cura | `longform.py` | `test_longform_fixes.py` |
| Rilevatore che scatta su numeri che misurano altro | la nota al modello dice che in quel caso non vale; decide il modello | `session.py` | `test_longform_fixes.py` |
| Stop della chat non ferma il Target Loop | un turno annullato ferma il loop, anche se era in coda | `target.py`, `target_api.py` | `test_target_fixes.py` |
| Stallo mai scattato se il giudice riformula | l'impronta è fatta solo di fatti; uno stato già visto non è progresso | `target.py` | `test_target_fixes.py` |
| Target oltre 8000 caratteri perde il centro | il testo è letto tutto, a blocchi | `target.py` | `test_target_fixes.py` |
| Criteri raggiunti mai riletti | una conferma finale prima di chiudere | `target.py` | `test_target_fixes.py` |
| Turni finiti male segnati fatti | solo `final` e `asked` sono «fatto» | `target.py` | `test_target_fixes.py` |
| Riassunto della compattazione scritto da note di note | i passi sono scelti per stare in una chiamata della sessione tecnica | `compaction.py`, `stack.py` | `test_compaction_room.py` |
| Compattazione continua senza che nessuno lo dica | tre di fila senza spazio: `repeating` nel rapporto, un avviso nel log | `compaction.py` | `test_compaction_room.py` |
| Nessun esito unico di una richiesta | un registro per richiesta, un risultato e il suo motivo | `tadamoo/job/record.py`, `session.py`, pagina | `test_job_record.py`, `test_job_page.py` |
| Un controllo non eseguito letto come superato | «verificato» solo se il controllo ha girato e ha detto sì | `tadamoo/job/record.py` | `test_job_record.py` |
| Run in background senza l'interruttore | il processo riceve `--persistence-file` | `serve/agent_runs.py` | `test_agent_gui_api.py` |
| Un solo rimando anche quando l'agente lavora ancora | rimandi finché i fatti mostrano lavoro nuovo; stesso rilievo due volte di fila: si dice alla persona | `agent_loop.py` | `test_completion_rounds.py` |
| Dopo un'aggiunta in corsa il controllo legge solo le parole aggiunte | legge la richiesta e ogni aggiunta, in ordine | `agent_loop.py` | `test_completion_rounds.py` |
| Obiettivo e controllo su ogni messaggio del Target Loop | i messaggi del loop non ne ricevono: li giudica il loop | `agent_loop.py`, `target.py` | `test_completion_rounds.py` |
| Un fallimento che si ripete riceveva solo una nota e poi la scheda alla persona | tra la nota e la scheda, una diagnosi esplicita fatta fuori dalla conversazione dà causa e un'altra strada; il codice scarta una «strada» che ripete la chiamata fallita | `tadamoo/job/unblock.py`, `course.py` | `test_job_unblock.py` |
| L'agente si fermava a chiedere cose già scritte nella richiesta o che poteva leggere da sé | la domanda è risolta con le parole della persona citate alla lettera, o con il passo per leggere il fatto; permessi, denaro, segreti, conferme e azioni irreversibili vanno sempre alla persona | `tadamoo/job/answer.py`, `agent_loop.py`, `planner_tools.py` | `test_job_answer.py` |
| I sette difetti di «Lavora fino in fondo», sessione tecnica in cloud | dal ramo dell'altra sessione, unito | `completion.py`, `agent_loop.py`, `llm/technical.py` | `test_completion.py`, `test_technical_place.py` |

Non corretto: una traduzione lunga dentro il Target Loop (non riprodotta).

## 3. Le sessioni tecniche

**Che cosa sono.** Uno slot a parte con un contesto corto (30.000 token, `--side-slot`) per le chiamate brevi dell'harness: triage,
riassunti, giudice, stima e piano dei testi lunghi. Una chiamata lo chiede con `cache_slot: "side"`; ogni uso ha il suo interruttore e
i suoi numeri in `side_uses.json` (`tadamoo/side_uses.py`).

**In locale.** La chiamata gira nello slot tecnico del motore, senza toccare la cache delle conversazioni. Lo slot non salva
checkpoint e non viene mai parcheggiato in RAM o su disco. Dal codice del motore, non misurato: le celle KV dell'ultima chiamata
restano in VRAM finché il pool non ha bisogno di spazio. Il contesto massimo dello slot è un limite, non una riserva.

**In cloud.** Una funzione senza una scelta propria segue il modello Primario: con un fornitore cloud come Primario anche `technical` e
`compaction` vanno lì (verificato con il registro vero). `cache_slot` non viene mai mandato a un fornitore esterno. Con il ramo unito, `place()` in
`tadamoo/llm/technical.py` decide per ogni chiamata breve dove gira: il fornitore che la persona ha forzato per la sessione tecnica;
la sessione del modello locale quando la conversazione è locale e ce l'ha; altrimenti il fornitore della funzione `technical`, come
richiesta breve senza stato; oppure da nessuna parte. Un fornitore fuori dal PC è usato quando la conversazione è già fuori o la
persona l'ha consentito. La finestra con cui l'harness pianifica su un fornitore è al massimo 30.000 token. Questa parte è scritta
e provata dall'altra sessione; qui ho eseguito i suoi test insieme ai miei.

**Agenti a riga di comando come fornitore.** Sono ammessi per le funzioni senza strumenti, aggiungono il loro prompt a ogni chiamata e
restituiscono `usage` vuoto: il costo non si vede. Non cambiato.

## 4. Le compattazioni

| Meccanismo | Che cosa fa | Modello |
|---|---|---|
| Mascheramento | i vecchi risultati degli strumenti diventano una nota con il file dove sono salvati | nessuno |
| Compattazione dentro il giro, piega dopo la risposta, `/compact` | la parte vecchia diventa una nota: riassunto, fatti, elenchi esatti di file e comandi, puntatori | funzione `compaction` |
| Riassunto della chat, livelli di riassunto | leggono tutto il testo, a pezzi | modello caricato |

**Che cosa legge il riassunto.** Non la conversazione intera: un campione dei passi (prima i messaggi della persona, poi i più recenti,
poi un po' dei più vecchi), al massimo 96.000 caratteri e 0,4 del budget. Il resto è coperto dagli elenchi fatti dal codice.

**Che cosa è cambiato.** Con una sessione da 30.000 token il campione non entrava in una chiamata: veniva tagliato in 4 parti, ogni
parte ridotta a 12 punti, e il riassunto scritto da quei 48 punti, in 5 chiamate. Ora il campione è scelto per stare in una chiamata
(64.500 caratteri a 30.000 token, 109.500 a 48.000) e il riassunto è scritto dai passi stessi. Quindi sì: per la compattazione si usa
solo ciò che entra nella finestra, in una chiamata, senza ciclo. Senza sessione, o in cloud, la chiamata legge ciò che leggeva.

**Compattazione continua.** Tutte le soglie sono quote del budget. Con una finestra impostata troppo piccola la parte fissa (prompt di
sistema, strumenti, passi recenti) non lascia spazio, e ogni compattazione è seguita da un'altra appena la conversazione cresce di un
decimo del budget; ognuna fa rileggere la conversazione al fornitore. Ora tre compattazioni di fila in questo stato mettono
`repeating` nel rapporto e in `/context`, e scrivono un avviso nel log con i numeri. Nulla viene cambiato da solo: lo spazio lo fa
solo l'impostazione della finestra.

**Non fatto.** Un tetto assoluto al contesto di lavoro per le finestre grandi; la coda tenuta in token assoluti; le parti in
parallelo in cloud; il rilascio delle celle dello slot tecnico a fine chiamata (proposta accettata, da provare prima sul motore).

## 5. «Lavora fino in fondo», Target Loop e Risposta lunga

**Non sono ancora un componente solo.** Restano tre ingressi (l'interruttore, i due pulsanti). Quello che ora hanno in comune è
l'esito: ogni richiesta, comunque sia partita, è un lavoro con un registro e un risultato.

**Il registro del lavoro** (`tadamoo/job/record.py`, `docs/job.md`). Si riempie dagli eventi dell'agente e da ciò che il controllo
finale restituisce, e si chiude una volta sola:

| Risultato | Quando |
|---|---|
| verificato | risposta finale, interruttore acceso, il controllo ha girato e non ha trovato nulla |
| risposto | risposta semplice, senza lavoro da controllare |
| non verificato | lavoro fatto, nessun controllo lo conferma (spento, non eseguito, mai chiesto): con il motivo |
| incompleto | qualcosa di chiesto non è soddisfatto: limite, loop, risposta tagliata, testo fuori misura, controllo che trova ancora |
| in attesa, fermato, fallito, interrotto | domanda alla persona, Stop, errore del modello, processo chiuso |

Il risultato è nell'evento `done`, in una riga sotto la risposta, nel registro di audit e nello stato salvato: dopo un riavvio un
lavoro che era in corso torna «interrotto», mai «fatto». «Verificato» richiede l'interruttore acceso, l'uso `completion_check`
acceso, e un controllo che ha girato e ha detto sì: un controllo non eseguito (`NotChecked`) o mai chiesto lascia «non verificato».

**I rimandi.** Dopo la prima nota l'agente viene rimandato ancora solo se da allora ha fatto lavoro nuovo (una chiamata riuscita non
già fatta, o un file cambiato). Una risposta senza lavoro, le stesse chiamate, o lo stesso rilievo due volte di fila dopo il lavoro
chiudono i rimandi, e ciò che resta è detto alla persona. Non c'è un numero fisso; valgono i limiti e le guardie anti-loop di ogni giro.

**Un fallimento che si ripete** (`tadamoo/job/unblock.py`). Quando lo stesso strumento fallisce allo stesso modo, o le chiamate
falliscono in fila, l'agente riceve prima una nota con i fatti, come prima. Se il fallimento torna, prima della scheda alla persona
una chiamata a parte legge solo la richiesta, il problema contato dal codice e le ultime sei chiamate fallite, e riempie un modulo:
causa, perché la stessa strada non può riuscire, un'altra strada, il primo passo, come capire che ha funzionato. L'agente la riceve
come consiglio, non come ordine tuo. Il codice la scarta se non nomina un'altra strada o se il primo passo ha quasi le stesse parole
di una chiamata fallita. Una volta sola per fallimento: se torna ancora, arriva la scheda. La chiede al modello della
conversazione, in una chiamata a parte, al livello di ragionamento di `fx_course_diagnosis` (la sessione tecnica non ragiona mai);
l'uso `course_diagnosis` la spegne. Senza sessione tecnica la chiamata occupa lo slot della conversazione: dopo, il contesto viene
riletto una volta. Il piano indicava la funzione `planner`: non l'ho fatto, perché i test esistenti fissano come la sessione
costruisce l'agente.

**Una domanda che non richiede te** (`tadamoo/job/answer.py`). Con l'interruttore acceso, quando l'agente vuole chiederti qualcosa
(con `ask_user`, o chiudendo la risposta con una domanda) una chiamata a parte legge le tue parole in questa richiesta e le domande.
Tre esiti per domanda: già detto da te (con le tue parole esatte citate), un fatto che l'agente può leggere con i suoi strumenti
(con il primo passo), oppure tuo. Decide il codice: una conferma sì/no, un segreto, ciò che nomina altre persone, e ogni domanda che
parla di permessi, denaro, invii, pubblicazioni, installazioni o cose che non si annullano non viene nemmeno mostrata a quella
chiamata e arriva a te. Una citazione vale solo se è nelle tue parole così come le hai scritte, ha almeno tre parole e riguarda la
domanda; la risposta a una scelta deve essere una delle opzioni offerte. Una scheda è risolta solo se lo sono tutte le sue domande.
Una domanda risolta e ripetuta arriva a te. Al massimo tre esami per richiesta. Ogni domanda risolta è scritta nella chat con la
fonte, e nel registro di audit. L'uso `question_answer` la spegne.

**La lunghezza** (`tadamoo/job/length.py`, `docs/job-length.md`). Una lunghezza dichiarata è un obiettivo con una banda (0,8–1,25;
0,97–1,03 se «esattamente»). Ogni parte è tenuta alla sua quota prima di essere consegnata; alla fine il testo è rimisurato. Fuori
banda la richiesta chiude `incomplete` con i numeri, anche quando il modello ha scritto con `write_long` e ha risposto «fatto».
Garantito: il conteggio e l'esito onesto. Non garantito: che il modello scriva le parole.

**Target Loop.** Stesso funzionamento, con cinque difetti in meno (tabella sopra). Resta un ciclo nel server che manda messaggi alla
conversazione, e ogni suo messaggio è ancora una richiesta intera.

**Risposta lunga.** Stesso motore; in più tiene la lunghezza, riprova sui guasti, non scrive su «grazie», e non lascia al modello un
testo con lunghezza dichiarata solo perché sta in una risposta.

## 6. Che cosa manca rispetto a quanto detto in questa sessione

1. Un solo controllo di fine giro al posto della catena (gate, lista, controllo, hook), con una nota sola.
2. I rimandi finché c'è progresso valgono per il controllo finale; gate, lista e hook hanno ancora ciascuno il suo conto.
3. Contratto scritto solo quando serve; un registro unico delle prove; giudizio solo su ciò che le prove non chiudono.
4. Pannello unico e rimozione dei due pulsanti; Target Loop dentro la conversazione.
5. Voce e app mobile: mostrano già il motivo di un esito incompleto, non la riga nuova.
6. Rilascio delle celle dello slot tecnico (motore), tetto di spesa, misure sui fornitori.

Perché i punti 1–4 non sono fatti qui. I punti 1 e 3 cambiano ciò che il giudice legge e la nota che l'agente riceve: nel piano sono
passi da validare con un modello reale (i 22 casi rifatti a mano), che qui non c'è. I punti 1 e 2 cambiano il comportamento che i
test esistenti di gate, lista e hook fissano, e il punto 4 toglie due funzioni con i loro 78 test: AGENTS.md riserva queste
decisioni al manutentore. Le due funzioni nuove (diagnosi e domande) sono provate solo con modelli finti: quanto spesso la diagnosi
propone davvero un'altra strada, e quanto spesso una domanda viene risolta bene, si vede solo con il modello reale.

## 7. Da provare con il modello reale

Per portare il ramo su una macchina senza pubblicarlo: `git fetch FILE.bundle claude/job-length-target:claude/job-length-target`.
Sul portatile (4090 da 16 GB) il motore è Strata, senza sessione tecnica: lì si provano lunghezza, registro del lavoro e Target Loop.
Le prove che richiedono la sessione tecnica (compattazione in una chiamata, riga `[server] kv`) aspettano la 5090.

- Un testo con lunghezza dichiarata (10.000 e 40.000 parole): quante parti chiedono un'aggiunta, quante chiamate in più, se
  l'ultima parte riscritta è più lunga, e l'esito sotto il testo.
- Lo stesso con un modello che scrive corto: deve chiudere «Non finito» con i numeri.
- Una conversazione lunga fino alla compattazione: una sola chiamata di riassunto nel log della sessione tecnica, e la qualità della
  nota rispetto a prima.
- La riga `[server] kv` dopo una chiamata tecnica: quanta VRAM resta occupata a slot fermo. È il dato che decide il rilascio.
- Un Target Loop con Stop dalla chat, e uno che non può riuscire: si deve fermare per stallo.
- Una richiesta che fallisce sempre allo stesso modo (un file che non c'è): dopo la prima nota deve arrivare la diagnosi con un'altra
  strada, e solo dopo la scheda. Da guardare: se la strada proposta è davvero diversa, e quanto costa la chiamata.
- Una richiesta che dice già la lingua o il formato, a un modello che lo chiede lo stesso: la domanda deve essere risolta con le
  tue parole citate, e la chat lo deve dire. Una domanda di gusto, o un «posso cancellare?», deve arrivare a te.
- Su 16 GB: se lo slot tecnico entra all'avvio (`the side slot did not fit` nel log); senza slot gli usi che lo richiedono non partono.

## 8. Test

- Nuovi, tutti con modelli finti: `tests/test_job_length.py` (23), `tests/test_job_record.py` (38), `tests/test_longform_fixes.py`
  (21), `tests/test_compaction_room.py` (7), `tests/test_target_fixes.py` (31), `tests/test_completion_rounds.py` (8),
  `tests/test_job_unblock.py` (12), `tests/test_job_answer.py` (21), `serve/tests/test_job_page.py` (4), uno in
  `tests/test_agent_gui_api.py`. Nessun test esistente è stato tolto o cambiato.
- Cartella `tests/` intera su Linux (esclusa `tests/core`, che richiede il motore compilato), dopo le due funzioni nuove: 7.441
  passati. Falliscono 17 test e 4 file non si caricano: gli stessi che falliscono su `22e369d` (percorsi di Windows, programmi e
  moduli non installati qui), compreso `test_cases_code_mode.py::test_the_edit_checks_read_the_folder`, che fallisce a caso.
  L'esecuzione intera aveva trovato 17 test rotti da una mia modifica (un parametro in più a `build_agent`): tolta, ripassano.
- `serve/tests/` non è stata eseguita tutta: qui è troppo lenta (61 file su 467 in 25 minuti). Eseguiti i file collegati alle
  modifiche (testo lungo, Target Loop, pagina, sessioni dell'agente): passano, tranne un test di `test_agent_sessions.py` che
  fallisce uguale su `22e369d`.
- Su Windows non è stato eseguito nulla.

