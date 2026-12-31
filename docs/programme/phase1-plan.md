# Fase 1: piano

Stato: **approvato dall'utente il 31 dicembre 2026, in realizzazione**. Base osservata: `master`, HEAD `515d60f05`.
Fonti: `../TaDaMoo_Claude_Handoff_Three_Phase_Programme.md`, `../state_of_art_4_GPT.md`, rilettura del codice di questa notte.

## Obiettivo
Chiudere la distanza fra ciò che l'utente si aspetta da TaDaMoo e ciò che TaDaMoo fa davvero.
Fuori da questa fase: nuove capacità non elencate qui, la cognizione sintetica, il motore C++, la pubblicazione su Internet.

## Decisioni dell'utente già prese
- Il livello `auto` può tutto: nessun limite nuovo, nessuna domanda in più.
- I difetti chiari si correggono con decisione. Diario, memoria di tre settimane, ricompilazione con riavvio entrano nella fase.
- Le lezioni si misurano e si analizzano.
- Una fase alla volta: obiettivi, piano, realizzazione. I lavori che attraversano più fasi stanno in `cross-phase.md`.
- A2A e Outbox passano alla sessione New-TaDaMoo.

## Lavori

### 1. Cancellare vuol dire cancellare
- Trovato: `AgentSessions.delete` (`serve/agent_sessions.py`) toglie cartelle e registro, ma non l'indice `past.db`. Oggi 218 conversazioni
  non più in elenco restano cercabili (7.123 pezzi).
- Fare: la cancellazione usa lo stesso `Forgetter` di «dimentica»: indice, scheda, messaggi in coda, note imparate solo da lì, note delle
  personalità. Una conversazione cancellata non può rientrare nell'indice da un lavoro partito prima.
- Finito quando: dopo la cancellazione `search_past` e `open_past` non trovano nulla, anche con l'indicizzazione in corso.

### 2. A2A
- Trovato: i task vivono solo in memoria (`Tasks._by_id`); al riavvio il chiamante riceve 404. `external-agent.json`, che lega programma e
  conversazione, è scritto senza sostituzione atomica.
- Trovato: il protocollo 1.0 vuole che l'invio aspetti la fine se il chiamante non chiede `returnImmediately`; il nostro risponde subito e
  legge un campo `blocking` che il protocollo non ha. Manca l'elenco dei task (`GET /tasks`).
- Trovato: il nostro client annulla il lavoro dell'altro agente se supera il tempo d'attesa, e non può rispondere a una sua domanda.
- Fare nel server: task su disco; dopo un riavvio il lavoro interrotto riprende nella sua conversazione, con l'avviso di controllare cosa è
  già stato fatto; elenco, storia, risposta in diretta (streaming), notifiche push, regole di attesa del protocollo.
- Fare nel client: lavori lunghi che si riprendono con il loro identificativo, risposta alle domande dell'altro agente, ricezione di file.
- Finito quando: un task avviato sopravvive a un riavvio vero del server di prova e il chiamante ottiene il risultato.

### 3. Outbox
- Trovato: nessun destinatario, nessuna pulizia, file riscritto per intero a ogni messaggio, nessuno strumento per il modello, nessuna pagina.
- Fare: archivio su database; destinatario, argomento, risposta a un messaggio, task collegato; ogni chiave vede i propri messaggi e quelli
  senza destinatario; lettura «solo i nuovi» e «al massimo N»; conferma con data e lettore; i letti spariscono dopo 30 giorni, i non letti mai.
- Fare: strumenti per il modello (lasciare, leggere, vedere se è stato letto) e pagina in Settings > Network.
- Farla conoscere al modello: descrizione degli strumenti e voce nel registro delle capacità, con quando usarla e quando no.
- Farla conoscere all'altro agente, che non sa che esiste:
  - la scheda A2A la dichiara come estensione (`capabilities.extensions`), con spiegazione breve, indirizzi ed esempi;
  - una pagina `GET /a2a/extensions/outbox/v1` contiene le istruzioni complete e gli esempi, scritti per un agente;
  - la prima risposta a ogni nuovo chiamante porta una nota breve nei metadati; il testo della risposta non cambia;
  - una capacità `outbox` nella scheda: chi chiede «come si usa?» riceve le istruzioni senza avviare il modello.
- Le rotte di oggi continuano a funzionare per Buddy e MUSE.
- Finito quando: un agente di prova che conosce solo A2A scopre l'Outbox, la usa e conferma un messaggio leggendo solo ciò che riceve.

### 4. Memoria di tre settimane
- Trovato: finestra di 14 giorni; le note più vecchie esistono ma non entrano da sole; nessun passaggio dalla memoria breve alla lunga.
- Fare: finestra di 21 giorni (anche dove è salvato il vecchio valore predefinito); un consolidamento periodico della sessione tecnica che
  porta nella memoria lunga ciò che torna più volte e unisce i doppioni. Nulla viene cancellato per età.
- Finito quando: note finte di 15, 20 e 22 giorni si comportano come previsto e una ricorrente passa alla memoria lunga.

### 5. Diario
- Trovato: non esiste. Ci sono note private delle personalità, indice delle conversazioni e schede.
- Fare: una pagina al giorno, scritta in prima persona da TaDaMoo tramite la sessione tecnica: cosa è successo, decisioni, errori e cosa ne
  ha imparato, cose rimaste aperte, cambiamenti di sé stesso. Ogni frase rimanda alla conversazione da cui viene. Le conversazioni private
  restano fuori; cancellare una conversazione toglie ciò che il diario ne diceva.
- Fare: strumento per rileggerlo, gli ultimi giorni in breve all'inizio di una conversazione, pagina in Settings > Memories con interruttore.
- Finito quando: in giorni finti il diario riporta i fatti con la fonte giusta e una conversazione successiva li usa.

### 6. Ricompilazione con riavvio
- Trovato: la catena esiste (`selfstudy`, `selfgit`, `local_release`), ma il rilascio parte solo per i difetti trovati dall'harness; una
  capacità nuova accettata resta nella copia, non in uso. Nessuna proposta ha mai percorso tutta la catena.
- Fare: ogni modifica accettata arriva fino al programma in uso: test, compilazione di ciò che serve, riavvio, controllo che risponda. Dopo il
  riavvio TaDaMoo riprende la conversazione e dice cosa è cambiato. Se la versione nuova non parte, torna la precedente.
- Finito quando: una modifica di prova fa tutto il giro su una copia usa e getta, e un'altra, guasta apposta, viene riportata indietro.

### 7. Lezioni: misura e analisi
- Trovato: 520 errori di strumenti nei registri. I più frequenti: `browse_url` 181, `edit_file` 151, `run_code` 41. `edit_file` sbaglia per lo
  stesso motivo da novembre a fine dicembre: le lezioni non bastano o non arrivano.
- Fare: per ogni lezione, quante volte è stata mostrata e se dopo l'errore è tornato; prova con e senza lezioni sugli stessi compiti;
  correzione della causa dove la causa è lo strumento (messaggio, tolleranza del confronto) e non il modello.
- Finito quando: esiste un numero prima/dopo per i tre strumenti e la pagina Lessons mostra quali lezioni servono.

### 8. Controllo di fine lavoro
- Trovato: legge un elenco delle chiamate e la risposta, non i risultati; «nel dubbio sì»; tasso di sì sbagliati ignoto.
- Fare: serie di casi finiti e non finiti, misura di sì e no sbagliati, poi correzione di ciò che la misura mostra, compreso dare al
  controllo i risultati e non solo i nomi delle chiamate.

### 9. Consumi e descrizione di sé
- Trovato: 27.999 righe di consumo su 38.565 senza funzione; il fornitore `lmstudio` è in realtà un modello cloud; `self_status` ha una
  frase rotta; `stack.py` passa un modello vuoto a `self_model`; due documenti descrivono uno stato superato; il registro attribuisce
  all'auto-sviluppo cose scritte a mano.
- Fare: correggere ognuna; il nome mostrato del fornitore dice cos'è davvero, senza cambiare le assegnazioni dell'utente.

### 10. File di stato
- Trovato: una ricerca automatica segnala 97 punti che scrivono JSON senza sostituzione atomica; molti sono file temporanei, altri sono stato
  vero (`external-agent.json`, regole di consenso, personalità, proposte). Vanno letti uno per uno.
- Fare: quelli che contengono stato usano la scrittura intera già presente (`userdata.replace_file`).

### 11. Base di test affidabile
- Fare: rilanciare da soli i test falliti nel giro completo, separare difetti veri, test superati e disturbi dell'esecuzione in parallelo;
  correggere i difetti. Nessun test viene tolto per far tornare i conti.

## Ordine
11 (per sapere da dove si parte), 1, 10, 2, 3, 4, 5, 7, 8, 9, 6. Il 6 è ultimo perché porta in uso tutto il resto.

## Dati e ritorno indietro
- Prima di cambiare formato, copia dei file toccati in `D:\TaDaMoo-tests\phase1\backup`.
- Outbox e task A2A nascono in database nuovi; il vecchio `outbox.json` viene letto una volta e conservato.
- Ogni lavoro ha i suoi commit: si torna indietro con un commit contrario. Nessuna pubblicazione.

## Prove
- Test automatici per ogni lavoro, su dati finti e cartella dati propria.
- Prova sull'applicazione avviata: server di prova con porta e dati suoi, pagine vere, modello vero (locale e cloud).
- Nessuna telefonata, messaggio, acquisto o invio a persone. L'agente di prova A2A è un programma locale.

## File
- Cambiano: `serve/a2a_server.py`, `serve/a2a_api.py`, `serve/outbox_api.py`, `serve/external_agent.py`, `serve/agent_sessions.py`,
  `serve/handler.py`, `serve/self_study.py`, `serve/memory_worker.py`, `serve/web/` (Network, Memories, Lessons, traduzioni),
  `tadamoo/a2a.py`, `tadamoo/tools/extra.py`, `tadamoo/past.py`, `tadamoo/forget.py`, `tadamoo/personal_memory.py`, `tadamoo/lessons.py`,
  `tadamoo/completion.py`, `tadamoo/llm/usage.py`, `tadamoo/awareness.py`, `tadamoo/stack.py`, `tadamoo/local_release.py`, i loro test e documenti.
- Nuovi: archivio Outbox, archivio task A2A, diario.
- Non si toccano: `src/`, `include/`, le personalità, i permessi, le chiavi.

## Rischi
- Riprendere un lavoro interrotto può ripetere un'azione già fatta: per questo l'agente viene avvisato e controlla prima.
- Il diario e il consolidamento usano la sessione tecnica, oggi assegnata a un fornitore cloud: il testo esce dal PC come già avviene per la memoria.
- Non cambiare nulla lascerebbe testi cancellati ancora cercabili e task persi a ogni riavvio.

## Non ancora approfondito
Notiziario e media, avatar e telefonia, app desktop e mobile, motore C++: verificato solo che ogni rotta chiamata dalle interfacce esiste nel
server. L'approfondimento si fa in questa fase; un difetto trovato lì entra nel lavoro 11.
