# Fase 1: rapporto di fine lavori (31 dicembre 2026)

Tutti gli undici lavori di `phase1-plan.md` sono scritti, provati e installati nella TaDaMoo in uso. Niente è stato pubblicato.
Commit da `73356a409` in poi su `master` (`git log --oneline 73356a409^..HEAD`).

## Piano e lavoro fatto

| Lavoro | Cosa c'è ora | Dove | Provato |
|---|---|---|---|
| 1. Cancellare | La conversazione sparisce anche da ricerca, scheda e code; le note imparate solo da lì restano, o seguono la scelta in Impostazioni, Memorie | `serve/agent_sessions.py`, `tadamoo/forget.py` | Test e programma vero (pezzi ricercabili da 6 a 0) |
| 2. A2A | I task restano dopo un riavvio e riprendono; invio, elenco e avvisi secondo il protocollo | `serve/a2a_server.py`, `serve/a2a_tasks.py`, `tadamoo/a2a.py` | Test e riavvio con modello vero |
| 3. Outbox | Destinatari, letti e non letti, risposte, pagina, strumenti del modello, guida per l'agente che si collega | `serve/outbox_store.py`, `serve/outbox_api.py`, `tadamoo/integrations/outbox_tools.py` | Test, pagina nel browser |
| 4. Memoria | Tre settimane; ogni giorno le note doppie si uniscono e quelle durature passano alla memoria lunga | `tadamoo/personal_memory.py`, `serve/memory_worker.py` | Modello vero e note vere |
| 5. Diario | Una pagina al giorno, cifrata, con i collegamenti alle conversazioni | `tadamoo/diary.py`, `docs/diary.md` | Modello vero (9 su 9) e 5 giorni veri scritti |
| 6. Riavvio dopo una modifica a sé stesso | La modifica accettata entra in uso; se non parte torna la versione di prima; la conversazione viene avvisata | `serve/self_study.py`, `tadamoo/local_release.py` | Copia usa e getta (9 su 9) |
| 7. Lezioni | Si conta quante volte una lezione è mostrata e se l'errore si ripete | `tadamoo/lesson_uses.py` | Test |
| 8. Controllo di fine lavoro | Legge i risultati e ciò che è stato scritto | `tadamoo/completion.py` | 38 casi con modello vero, due giri |
| 9. Consumi | Ogni chiamata al modello locale ha un nome; il modello può dire quale modello è | `serve/service_tadamoo.py`, `tadamoo/awareness.py` | Test e registro vero |
| 10. File di stato | Scritti interi, un file danneggiato viene messo da parte | `serve/userdata.py` e chi lo usa | Test |
| 11. Test | Ogni fallimento spiegato e corretto | vedi sotto | Giro completo |

Controllo di fine lavoro, sui 38 casi: prima 9 «finito» sbagliati su 17 e 1 «non finito» sbagliato su 21; ora nessuno.

## Difetti trovati lungo la strada

- Dal 30 novembre la sessione tecnica rifiutava ogni chiamata senza lunghezza dichiarata: il controllo di fine lavoro e le note non partivano.
- Lo script di avvio interrogava Windows una volta per ogni porta aperta: 49 secondi, ora 4.
- L'Outbox non mostrava i messaggi arrivati dopo il caricamento della pagina.
- Piani e Lezioni avevano pulsanti bassi in una finestra stretta; in Memorie mancavano i testi di alcune voci.
- Gli errori più frequenti degli strumenti (`edit_file`, `run_code`, siti che rifiutano i programmi) corretti alla causa.

## Prove

- Giro completo di `tests/` e `serve/tests/`: 14.439 superate, 12 fallite, 152 saltate. Le 12 sono state corrette e rilanciate una per una: passano.
  Il giro intero non è stato ripetuto dopo le correzioni.
- Voce 2.252 superate. App telefono 445. Motore 296 su 296 nella copia installata. App per PC: compilata.
- Tutte le pagine a cinque larghezze e in due lingue nel browser vero.
- Test adattati perché l'interfaccia era cambiata apposta: altezza dei comandi sul desktop compatto (24 invece di 30). Gli altri adattati
  avevano dati finti non aggiornati o dipendevano dal disco e dalle porte del PC. Nessun test tolto; uno spostato di cartella.

## Non provato

- Telefonate vere: 22 su 30 di quelle di metà dicembre finirono senza conversazione. Serve il tuo permesso.
- Notiziario, avatar dal vivo e una conversazione a voce con una persona: solo test automatici.
- Il giro di auto-sviluppo su una proposta scritta dal modello: provata la parte dall'accettazione in poi.
- Se le lezioni riducono davvero gli errori: ora si misura, i numeri arriveranno con l'uso.

## Effetti sui dati

- Le conversazioni e i messaggi dell'Outbox sono tutti presenti. Le 550 note sono diventate 522: 102 testi riuniti o riscritti, e ognuno è
  conservato dentro la nota nuova.
- Copia di prima in `D:\TaDaMoo-tests\phase1\backup`.
- Nuovi file nella cartella dati: `outbox.db` e il diario cifrato; `a2a-tasks.db` e `lesson-uses.json` nascono al primo uso.
- Permessi: a livello `auto` nessun limite nuovo; la sola domanda in più, decisa dopo il rapporto, è quella sul codice di TaDaMoo. Diario e memoria usano la sessione tecnica: quando è assegnata a
  un fornitore cloud il testo esce dal PC, come già avveniva.

## Tornare indietro

- Programma: i vecchi eseguibili sono in `bin.prev` della copia; l'ultima versione di prima è il commit `d8f19d2639` della copia.
- Un solo lavoro: `git revert` dei suoi commit e una release locale.
- Dati: rimettere i file dalla copia di sicurezza a programma spento.

## Resta aperto

- Il servizio vocale acceso è partito il 28 dicembre: userà il codice nuovo al prossimo avvio.
- L'app del telefono ha una piccola novità (il pulsante che porta in fondo alla chat) e va reinstallata per averla.

## Decisioni prese dopo il rapporto

- Le 218 conversazioni vecchie fuori elenco sono state cancellate dalla ricerca.
- Gli scambi a voce con risposta diretta non si salvano.
- A livello `auto` TaDaMoo chiede prima di modificare il proprio codice e prima di installare la modifica (`tadamoo/own_code.py`).
