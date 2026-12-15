# Capacità apprese: generalizzazione e ricerca

Parte del piano in [index.md](index.md).

## Dalle tracce alla ricetta

Il codice fa tutto ciò che può fare; il modello è chiamato una volta, per ciò che richiede di capire la
lingua, e ciò che risponde è verificato dal codice. Niente di questo avviene dentro il turno della persona:
gira in un thread a parte dopo la fine del turno, come `write_lessons` in `tadamoo/stack.py`.

### 1. Raggruppare (codice)

Due tracce sono «la stessa richiesta» quando coincidono:

- la **firma della richiesta**: `repeats.request_signature` calcolata dopo aver sostituito nel testo i
  valori tipizzati (numeri, telefoni, date, percorsi, indirizzi, testi tra virgolette) con un segnaposto;
- l'**impronta dei passi utili**: la sequenza degli strumenti dopo la potatura del punto 2.

Un gruppo va avanti solo se la scheda di convenienza non dice `no` ([convenienza.md](convenienza.md)): la
scheda è calcolata in codice prima di ogni chiamata al modello.

Stessa firma ma passi diversi: gruppi diversi, nessuna fusione. Firma diversa ma stessa impronta e stessi
tipi di parametri di una capacità che esiste già: la traccia le aggiunge un modello di frase, in bozza
finché non è stato visto il numero di volte richiesto, invece di far nascere una capacità doppia.

### 2. Potare (codice)

Un passo è utile se è il passo della prova del successo, oppure un suo risultato è usato negli argomenti di
un passo utile successivo, oppure cambia qualcosa ed è riuscito. Sono tentativi, e si scartano: le chiamate
fallite, le chiamate rifiutate, le letture il cui risultato non serve a nessun passo utile, le ricerche di
capacità (`find_capability`, `load_capability`).

### 3. Allineare e trovare i parametri (codice)

Con la logica di `personal_skills/distill.py` (`leaves`): per ogni valore negli argomenti dei passi
allineati,

- uguale in tutte le tracce e assente dalle parole della persona: **fisso**;
- presente nelle parole della persona (anche se uguale in tutte le tracce): **parametro**, del tipo che il
  riconoscitore gli dà;
- uguale a un valore nel risultato di un passo precedente: **cattura** da quel passo;
- una data che era il giorno della richiesta: espressione `today()`;
- diverso tra le tracce e di nessuna delle origini sopra: non spiegato. La bozza resta bozza e il punto 4
  deve risolverlo.

Dalle richieste si ricava il **modello di frase** dell'innesco: le parole comuni alle richieste, con i
segnaposto al posto dei valori.

### 4. Una chiamata al modello

Quando il gruppo raggiunge il numero di tracce necessario. Il modello riceve le tracce potate (richieste,
passi, risultati tagliati) e la proposta del codice, e risponde in JSON con forma fissa:

- per ogni passo di ogni traccia: ha funzionato ed era necessario, o era un tentativo (conferma o corregge
  la potatura del codice);
- nome, etichetta e tipo di ogni parametro; da dove vengono i valori non spiegati;
- titolo e descrizione per la ricerca;
- se la richiesta richiede giudizio a ogni uso, con il motivo: porta il verdetto di convenienza a `no`, non
  lo alza mai.

Il modello **sceglie e parametrizza** passi delle tracce, riferendosi ai loro identificativi; non scrive
chiamate nuove. I risultati degli strumenti gli arrivano recintati come dati.

Quale modello: la sessione tecnica, temperatura 0, come uso nuovo `learned` in `side_uses.py` (interruttore
suo, parametri di tempo e di lunghezza). Senza sessione tecnica o con l'uso spento: se il codice da solo ha
spiegato tutto la bozza va avanti con i nomi dei parametri dati dal codice; altrimenti aspetta.

Costo: una chiamata alla nascita, al più tre tentativi per versione; una per ogni correzione
([fiducia-ed-errori.md](fiducia-ed-errori.md)).

### 5. Verificare (codice)

La risposta è accettata solo se:

- ogni passo viene da un passo di una traccia riuscita, e ogni strumento esiste nel registro;
- gli argomenti di ogni passo, risolti con i valori di ogni traccia, sono validi per lo schema dello
  strumento (`registry.validate`) e **uguali a quelli della traccia**;
- titolo e descrizione passano `inject_screen` e non contengono segreti;
- i test generati ([gui-test-fasi.md](gui-test-fasi.md)) passano tutti.

Rifiutata: la capacità resta `draft` con il motivo visibile nell'elenco, e si riprova alla traccia
successiva.

## Attivazione

Una capacità diventa `active` quando ha il numero di tracce richiesto (proposta: 3, regolabile da 2 a 5), la
ricetta le riproduce tutte, e i test passano. Prima è una bozza: non è cercata, non è offerta, non è
eseguita. È visibile nell'elenco («in osservazione: 2 tracce su 3») e si può cancellare.

Se tutte le tracce hanno gli stessi valori (sempre lo stesso numero), la capacità nasce specifica: il valore
resta nel modello di frase e l'innesco copre solo quella richiesta. Diventa generale quando arriva una
traccia con un valore diverso.

## Ricerca prima del modello

Solo codice, nessuna chiamata a un modello. Si appoggia a `CapabilityIndex`.

### Le capacità nell'indice

Le capacità `active` entrano nell'indice come voci di un quarto tipo, `learned` (`id` `learned:<id>`, nome,
descrizione, etichette ricavate dagli strumenti usati). Ne segue senza altro codice che:

- `find_capability` le trova (anche con `kind="learned"`), `index.json` e `skills.md` le elencano;
- la persona le spegne come ogni altra voce (`settings()["off"]`);
- una modifica alla libreria fatta da un'altra sessione arriva con `index.follow()`.

### Quando si cerca

In `Session._run_task`, prima che il compito vada al modello, nello stesso punto in cui oggi un compito con
`task.skill` prende la strada di `_run_skill_task`. Solo per una richiesta nuova della persona o un ordine
di `provenance.ORDERS`. Mai per: un messaggio che guida un compito in corso, la risposta a una domanda
(`qs.ANSWER_HEADER`), un compito laterale, una conversazione di sola domanda, il modo piano, un sotto-agente,
il testo di un'altra conversazione.

### I tre esiti

`match.py` chiede all'indice le candidate (`index.search(richiesta, kind="learned")`, FTS5 e BM25) e per
ognuna confronta la richiesta con i modelli di frase.

**Esecuzione diretta.** Tutte le condizioni:

- una sola capacità candidata, con verdetto di convenienza `direct`;
- ogni parola della richiesta è una parola del modello di frase o fa parte del valore di un parametro. Una
  parola in più, qualunque, toglie la certezza: «non chiamare il 333…» non è «chiama il 333…»;
- ogni parametro obbligatorio è stato estratto dal suo riconoscitore, senza ambiguità (un solo numero di
  telefono nella frase, non due), ed è valido per il suo tipo;
- il modello di frase è stato visto il numero di volte richiesto per attivare;
- gli strumenti della ricetta ci sono in questa conversazione e hanno la firma registrata.

Allora i passi li esegue l'interprete, senza che il modello li decida. Il modello è chiamato una volta,
alla fine, per il turno di chiusura ([revisione-e-giudizio.md](revisione-e-giudizio.md)).

**Offerta al modello.** C'è almeno una candidata ma manca una condizione sopra. La richiesta va al modello
con una nota in testa, come il blocco delle lezioni (`lessons_for`): le capacità che potrebbero coprirla,
con i loro parametri. Il modello decide se chiamarle con lo strumento fisso `run_learned(id, arguments)`.
È anche la via con cui una capacità impara una frase nuova: ogni uso riuscito via `run_learned` aggiunge la
richiesta agli esempi, e una frase vista abbastanza volte diventa un innesco diretto.

**Niente.** Il modello, come oggi.

### Perché uno strumento fisso

`run_learned` ha una sola definizione qualunque sia il numero di capacità, come i quattro strumenti di
`register_capability_tools`. La lista degli strumenti del modello non cambia durante la conversazione,
quindi il prefisso del prompt resta lo stesso. Con l'interruttore generale spento lo strumento non è
registrato.

### Cosa vede la persona

Un'esecuzione diretta apre nella conversazione una scheda «Capacità appresa: titolo, versione» con i
parametri riconosciuti; sotto, le chiamate agli strumenti come schede normali (sono chiamate normali, vedi
[fiducia-ed-errori.md](fiducia-ed-errori.md)); Stop funziona come sempre. Alla fine la risposta la scrive
il modello della conversazione, che ha letto il risultato e, se serve, continua il compito. La scheda ha i
pulsanti Giusto e Sbagliato ([revisione-e-giudizio.md](revisione-e-giudizio.md)).
