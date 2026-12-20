# Efficienza dell'harness: prova del 20 dicembre 2026

Domanda della prova: su una serie di richieste normali l'harness perde tempo, rimanda il modello a rifare, o ha passaggi
che non servono?

Risposta in breve: in questa serie no. Dodici richieste, nessun rimando al lavoro, nessun nuovo tentativo, nessun ciclo.
Il tempo proprio dell'harness è il 16% del totale e sta in due punti precisi. Il costo fisso più grande non è di tempo ma
di token: ogni chiamata al modello porta con sé 155 strumenti. Un difetto vero è uscito nella prova sull'app, ed è
corretto (ultima sezione).

## Come è stata fatta

- Server di prova con motore finto sulla porta 7252, cartella dati sua; conversazioni vere dalle stesse rotte che usa la
  pagina della Chat (`/api/agent/sessions`). Modello: Qwen 3.8 Flash dal cloud, per tutto, sessione tecnica compresa.
- Dodici richieste in sette conversazioni: domande su file di dati, correzione di codice con test, sole parole, un
  compito a più passi, una cosa lasciata a te, un testo lungo, un errore da correggere per strada.
- Per ogni richiesta: tempo dal messaggio alla fine, chiamate del modello principale e della sessione tecnica (dal
  registro delle chiamate), strumenti, attese di una tua risposta (date subito dallo script), e il tempo che nessuna di
  queste spiega.
- Lo script è `tests/live/harness_efficiency.py`; i risultati sono in `D:\TaDaMoo-tests\efficiency\run1` e `run2`.

Limiti: una serie sola, un modello solo e dal cloud. I tempi della sessione tecnica sono quelli di un modello cloud, non
del posto laterale del motore locale. Il numero delle chiamate e l'ordine dei passaggi non dipendono dal modello; i
secondi sì.

## I numeri

| | secondi | parte |
|---|---|---|
| Totale delle dodici richieste | 375 | 100% |
| Modello principale | 300 | 80% |
| Strumenti | 14 | 4% |
| Attese di una tua risposta | 1 | 0% |
| Tempo dell'harness, non spiegato dagli altri | 60 | 16% |

Chiamate della sessione tecnica per richiesta: l'obiettivo (accanto al lavoro, non lo fa aspettare), il controllo finale
(circa 1 secondo, prima della fine), i suggerimenti (dopo la fine, non fanno aspettare). Nella prima richiesta di una
conversazione, una in più: il nome dell'argomento.

## Dove va il tempo dell'harness

1. **Primo messaggio di una conversazione: da 5,5 a 7,5 secondi prima che il modello cominci.** Circa 3 secondi sono
   l'avvio del processo della conversazione. Altri 2 o 3 sono una chiamata alla sessione tecnica che dà un nome
   all'argomento, e il modello aspetta che finisca: serve a scegliere le note e le conversazioni passate da allegare
   (`tadamoo/topic.py`). Viene fatta anche quando non c'è nessuna nota da cercare. Dalla seconda richiesta in poi questo
   tempo non c'è.
2. **Fine di ogni richiesta: circa 1 secondo.** È il controllo finale di «Work until done». Gira anche per un
   «grazie, va bene così», dove l'obiettivo scritto all'inizio era vuoto.

## Il costo fisso: gli strumenti

Catturato con un fornitore finto locale che registra quello che la conversazione manda:

- Una chiamata al modello è lunga circa 155.000 caratteri, cioè circa 39.000 token, anche per «grazie».
- L'88% sono le descrizioni di 155 strumenti (137.000 caratteri). Il prompt di sistema è l'11% (17.000).
- I gruppi più grossi: piani (22 strumenti, 21.500 caratteri), conoscenza (12, 13.900), controllo del computer (13,
  10.800), browser (10, 7.100), compiti (9, 5.200). Insieme sono 66 strumenti e il 43% del testo degli strumenti.
- Con il cloud quei token sono quasi tutti letti dalla cache. Sul motore locale occupano 39.000 token della finestra in
  ogni conversazione e vanno letti per intero la prima volta.

## Che cosa non è stato visto

- Rimandi del controllo finale: zero su dodici. La richiesta con una parte lasciata a te è passata senza rimando.
- Nuovi tentativi, errori del modello, cicli, note di rotta: zero.
- Il testo lungo (circa 2.500 parole) è uscito in una sola chiamata di 127 secondi, senza parti e senza tagli: con un
  modello cloud il limite di uscita non si tocca. Il percorso dei testi lunghi a parti, che serve con il modello
  locale, questa prova non lo esercita.

## Trovato nella prova sull'app, e corretto

Nella conversazione «aggiungi un contatto ai Contatti di TaDaMoo»: dopo «Sviluppalo» e «No, aspetta lo strumento», il
controllo finale ha letto la richiesta come non soddisfatta e ha rimandato l'agente al lavoro. L'agente ha fatto altre
quattro chiamate a vuoto e poi ha risposto che il controllo aveva ragione. Era il controllo a non sapere della tua
scelta. Ora una richiesta che lasci in attesa dello strumento nuovo non viene controllata
(`PersonAsk.left_waiting` in `tadamoo/selflimits.py`, letto da `_before_end` in `tadamoo/agent_loop.py`).

Nella stessa conversazione, prima di segnalare il limite, il modello ha provato a muovere il puntatore del mouse e a
cercare nelle cartelle dei dati veri: due domande di permesso, negate a mano. Non è un difetto di tempo: è il modello
che cerca un'altra strada prima di segnalare.

## Decise da te la sera del 20 dicembre

- **Nome dell'argomento:** l'harness lo trova da sé con la sessione tecnica, senza far aspettare. Fatto: la prima
  richiesta parte subito con le parole trovate dal codice, il nome arriva accanto al lavoro e vale dalla richiesta dopo.
- **Controllo finale su un grazie:** saltato. Fatto: quando chi scrive l'obiettivo dice che il messaggio non chiede
  niente, non c'è nessun controllo.
- **I 155 strumenti:** revisione approfondita, in `tool_exposure_review.md`.

## Le decisioni com'erano

- Il nome dell'argomento al primo messaggio: lasciarlo com'è, oppure saltarlo quando non ci sono note né conversazioni
  passate, oppure farlo partire insieme all'avvio del processo.
- Il controllo finale quando l'obiettivo è vuoto (un saluto, un grazie): farlo lo stesso, o saltarlo.
- I 155 strumenti a ogni chiamata: quali gruppi offrire solo quando servono.
