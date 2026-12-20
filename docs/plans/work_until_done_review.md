# «Work until done»: revisione del 20 dicembre 2026

Domanda della revisione: il controllo fa quello per cui era nato, cioè verificare che l'obiettivo chiesto dal prompt sia
stato raggiunto, senza far rifare il lavoro?

Risposta: com'era, no. Non verificava il risultato: leggeva l'inizio della risposta finale e un conteggio delle
chiamate, e a ogni «no» ordinava «fai la parte mancante». Il codice è `tadamoo/completion.py`, chiamato da
`_before_end` in `tadamoo/agent_loop.py`; l'interruttore è `tadamoo/persistence.py` e comanda solo questo controllo.

## Che cosa ha fatto nell'uso reale

Contato sui registri `audit.jsonl` della cartella dati (`harness/<cartella>/audit.jsonl`), dal 5 novembre al 20 dicembre:

- 143 richiami in 15 cartelle di lavoro: 120 decisi dal lettore (la sessione tecnica), 23 dalla regola sulle parole
  («non sono riuscito», «I could not»).
- 93 al primo giro, 50 al secondo: una volta su tre il primo richiamo non è bastato.
- Dopo la nota l'agente ha fatto altre chiamate di strumenti in 109 casi su 143: da 1 a 5 in 58 casi, da 6 a 20 in 32,
  più di 20 in 19. In tutto 1.495 chiamate.

Limite della misura: le chiamate dopo la nota sono contate fino al controllo successivo, ai suggerimenti di fine
richiesta o a cinque minuti di silenzio. Il conteggio non dice se quel lavoro in più era utile.

## Difetti trovati

1. **Tagliava la risposta e poi la giudicava troncata.** Al lettore arrivavano i primi 2.500 caratteri della risposta e
   i primi 1.500 della richiesta. Note reali: «The final answer is truncated mid-sentence».
2. **Nessuna prova del lavoro.** Il lettore vedeva solo una riga di conteggio («3 tool calls, 0 file writes»), non le
   chiamate. Note reali: «claims the file was edited, but the Work line reports 0 file writes».
3. **Il conteggio era dell'intera conversazione**, non della richiesta: `_work_line` sommava le chiamate di tutte le
   richieste precedenti.
4. **La regola sulle parole contraddiceva il lettore.** Al lettore era detto che un «non si può fare» onesto vale come
   fatto; la regola rimandava al lavoro qualunque risposta con «non sono riuscito», anche su un dettaglio. Nella prova
   del 20 dicembre è stata questa regola a spingere il modello a cercare nel profilo dell'utente dopo che la richiesta
   era già stata chiusa nell'altro modo.
5. **Una domanda alla persona contava come lavoro non finito.** Note reali: «asks for confirmation instead of acting»,
   «keeping the 13k version and asking for confirmation». Il richiamo spingeva l'agente ad agire senza la conferma che
   aveva chiesto.
6. **Giudicava il modo, non il risultato.** Note reali: «performed extra verifications despite the instruction»,
   «not completed in one single response». Nessun lavoro in più può rimediare.
7. **La nota chiedeva sempre di fare**: «do the missing part, then answer again», anche quando non mancava nulla.
8. **Nessun obiettivo fissato all'inizio.** La scheda della missione tiene i primi 300 caratteri della richiesta; non
   ci sono criteri scritti alla partenza con cui confrontare il risultato alla fine.
9. **Il lettore cambiava senza dirlo.** Le chiamate della sessione tecnica che il motore locale non prendeva passavano
   a un fornitore esterno (797 in sette giorni su Z.AI), con l'interruttore «sessione tecnica su fornitori esterni»
   spento. Corretto insieme al consenso per il passaggio a un altro fornitore (`docs/harness.md`).

## Che cosa è cambiato

- Il lettore riceve la richiesta, **le chiamate di questa richiesta** (lo stesso elenco del controllo «review»), la
  riga di conteggio e la risposta. Ogni testo intero se ci sta, altrimenti inizio e fine con la riga «tolto dal
  controllo, non dall'agente». Le misure si adattano alla finestra della sessione tecnica.
- Regole nuove del lettore: decide dalle prove; una risposta che si ferma per chiedere qualcosa alla persona è «sì»;
  un «non si può fare» onesto è «sì»; «no» solo se manca una parte chiesta e altro lavoro la può dare; mai «no» per il
  modo in cui è stato fatto il lavoro; nel dubbio «sì».
- La regola sulle parole è tolta: le parole della risposta, da sole, non rimandano più nessuno al lavoro.
- La nota all'agente: «il controllo ha trovato che forse manca questo; non rifare ciò che è fatto; se è fatto, di' in
  una frase dov'è il risultato e tieni la risposta; se manca davvero, fai solo quella parte».
- La riga di conteggio conta le chiamate della richiesta in corso.
- **L'obiettivo è fissato all'inizio** (deciso il 20 dicembre: «una chiamata ci sta»). Quando una richiesta comincia, la
  sessione tecnica scrive che cosa la richiesta chiede di raggiungere: fino a sei esiti verificabili, con i limiti
  della richiesta dentro (nomi, numeri, formati, «non fare»). La scrittura corre accanto al lavoro, senza farlo
  aspettare. Gli esiti restano nella scheda della missione (sopravvivono alle compattazioni) e alla fine il lettore li
  confronta uno a uno con le prove. Ciò che la persona aggiunge mentre l'agente lavora aggiunge i suoi esiti; una
  richiesta nuova ricomincia. Con la nota «controllo che la richiesta sia soddisfatta» accesa, la chat mostra
  l'obiettivo appena scritto.

## Misura prima e dopo

Dodici casi scritti a mano sulla forma dei difetti trovati (otto richieste soddisfatte, quattro no), lettore
Qwen 3.8 Flash: `completion.py` com'era dà 8 verdetti giusti su 12, quello nuovo 12 su 12. I quattro errori del vecchio:
elenco lungo giudicato troncato, file creato da un comando, domanda di conferma, «non posso» onesto. I quattro casi
davvero incompleti sono riconosciuti da entrambi. Esiti in `D:\TaDaMoo-tests\work-until-done\qwen38flash.json`.

Limiti: i casi li ho scritti dopo aver visto i difetti, quindi è un confronto di sviluppo, non una prova; non è
provato con il lettore dell'uso reale (la sessione tecnica del modello locale).

Sull'app di prova, nella richiesta dei contatti del 20 dicembre, il controllo ha letto la risposta «non aggiunto, la
richiesta resta annotata» e l'ha lasciata passare.

Con l'obiettivo scritto all'inizio, sugli stessi dodici casi: 11 giusti su 12. Il caso che resta è «installa il
pacchetto, non fare altre verifiche», dove l'agente le verifiche le ha fatte: l'obiettivo contiene il «non fare», il
lettore lo trova violato e lo dice all'agente. La nota non chiede lavoro: porta a un'ammissione nella risposta. Sulla
app di prova, alla richiesta «crea a.txt con uno e b.txt con due, non creare altri file», l'obiettivo scritto è stato
di tre esiti (i due file e «nessun altro file»), costo circa 290 token, e il controllo finale ha detto sì.

## Gli altri controlli di fine turno

Rivisti con lo stesso criterio: verificano dalle prove? chiedono di rifare? scavalcano una domanda alla persona?
L'ordine nel codice è: controlli del progetto, elenco dei compiti, confronto con le parole, «work until done», hook di
stop. Ognuno può rimandare l'agente al lavoro per conto suo.

| Controllo | Che cosa guarda | Nei registri | Esito della revisione |
|---|---|---|---|
| Controlli del progetto (gate, `gate.py`) | i comandi di verifica che hai elencato, eseguiti davvero quando sono cambiati dei file | mai scattato: nessun comando in elenco | verifica dalle prove e chiede di correggere ciò che fallisce; nulla da cambiare |
| Elenco dei compiti aperti (`TODO_NOTE`) | la lista scritta dal modello, non il risultato | non registrato finora | la nota diceva «finiscili»: ora dice di non rifare ciò che è fatto, di segnarlo, e di lasciare aperto ciò che aspetta la persona; il rimando ora viene registrato |
| Confronto con le parole della richiesta (review, `review.py`) | le chiamate fatte, contro ciò che la richiesta nomina alla lettera | 100 letture, 27 rimandi, 103 chiamate dopo | corretto, vedi sotto |
| Hook di stop | i tuoi script | mai scattato | sono regole tue; nulla da cambiare |
| Confronto con la scheda (prompt analysis, `pipeline.py`) | lunghezza, formato, lingua misurati sulla risposta | spento («Off») | non rivisto: spento |

**Il confronto con le parole (review).** Guarda già le prove, ed è il controllo che il 20 dicembre ha fermato una nota
salvata contro un «non in un file». Difetti trovati nelle 27 note reali: giudicava il risultato e non le parole
(«documento quasi scientifico», «la ricerca»); rimandava chi aveva già detto chiaramente che cosa non aveva fatto e
perché; rimandava chi si era fermato a chiedere; contava come violazione un nome corretto perché scritto male nella
richiesta; tagliava la risposta a 3.000 caratteri; la nota diceva «rifai quella parte». Cambiato: quelle quattro
situazioni valgono «sì», i testi lunghi arrivano con inizio e fine, la nota dice «non rifare il lavoro: cambia solo
quella parte». Resta com'era la regola sullo strumento nominato: uno strumento sostituito con un altro è «no» anche se
la risposta lo dice. Dieci casi a mano con Qwen 3.8 Flash: 6 o 7 giusti prima (cambia da un giro all'altro), 9 dopo;
quello che resta è un elenco lungo in cui il lettore giudica ancora un valore.

## Deciso e fatto dopo la revisione (20 dicembre)

- **Un solo rimando.** Con un «no» l'agente riceve la nota una volta sola. Se dopo la sua nuova risposta il controllo
  trova ancora qualcosa, non lo rimanda più: lo scrive a te sotto la risposta («Controllo finale: questo potrebbe
  mancare ancora…»), sempre visibile.
- **Un solo controllo finale.** Il confronto con le parole della richiesta è dentro il controllo di «work until done»:
  una chiamata, una voce. `tadamoo/review.py`, il suo interruttore e la sua nota sono tolti. Con «work until done»
  spento non c'è nessun controllo finale.
- **Il lettore risponde in due righe:** che cosa la risposta lascia apertamente a te (quella parte è chiusa e non
  viene richiesta), poi il verdetto. Sui 22 casi a mano con Qwen 3.8 Flash: 21 verdetti giusti (11 su 12 e 10 su 10);
  quello che resta è un «non fare» già violato.
- **Una richiesta lasciata in attesa di uno strumento nuovo non viene controllata.** Trovato sull'app: dopo «No,
  aspetta lo strumento» il controllo rimandava l'agente al lavoro. È una tua scelta, non un lavoro mancato.
- **Nell'uso:** nella prova di efficienza (dodici richieste vere, `harness_efficiency_review.md`) nessun rimando.

## Aperto

- **Una risposta che rinuncia troppo presto** non viene più spinta a cercare un'altra strada: resta la risposta, e chi
  decide è la persona.
- **Il controllo gira anche quando l'obiettivo scritto all'inizio è vuoto** (un saluto, un grazie): circa un secondo.
  Saltarlo in quel caso è una tua decisione.
- Non provato con il lettore dell'uso reale (la sessione tecnica del modello locale): tutte le misure sono con
  Qwen 3.8 Flash.
