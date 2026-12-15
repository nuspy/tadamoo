# Capacità apprese: revisione del risultato e giudizio della persona

Parte del piano in [index.md](index.md).

Il risultato di una ricetta non va mai dalla ricetta alla persona. Lo legge prima il modello della
conversazione, e la persona può poi dire se l'azione era giusta. Tutti e due i giudizi possono far
correggere la capacità.

## Il turno di chiusura

Dopo l'ultimo passo di una ricetta il compito passa sempre al modello della conversazione. Le chiamate
della ricetta sono già nella conversazione come chiamate normali; l'harness aggiunge una nota: quale
capacità e versione, con quali parametri, quale prova del successo è stata trovata. Il modello:

- confronta il risultato con la richiesta;
- scrive la risposta, con la voce della conversazione (non esiste una risposta scritta dall'harness);
- se manca qualcosa prosegue con gli strumenti, che passano dai permessi come sempre.

Con l'offerta al modello (`run_learned`) questo turno c'è già: il risultato gli torna come risultato dello
strumento. Con l'esecuzione diretta è l'unico turno di modello del compito.

Perché il modello della conversazione e non la sessione tecnica: conosce il contesto e la persona, può
proseguire, e nei turni successivi sa cosa è stato fatto.

### Come il modello boccia

Due segnali, tutti e due scritti in `runs.jsonl`:

1. **Esplicito.** Uno strumento fisso, `learned_report(run, problem, reason)`, registrato `PURE` insieme a
   `run_learned`. Il modello lo chiama solo quando qualcosa non va: la ricetta non doveva partire, un
   valore era sbagliato, un passo ha fatto altro, il risultato non risponde alla richiesta.
2. **Implicito, in codice.** Dopo la ricetta il modello ha rifatto un suo passo con argomenti diversi, o ha
   fatto altre chiamate che cambiano qualcosa: la ricetta non bastava.

Regole:

- Il silenzio del modello non è una conferma. La prova del successo resta quella in codice
  ([dati-e-cattura.md](dati-e-cattura.md)): il modello può bocciare, non promuovere.
- Una bocciatura è un fallimento di categoria `reviewed` e conta per la sospensione come gli altri
  ([fiducia-ed-errori.md](fiducia-ed-errori.md)). Una sola non fa partire la correzione.
- Se dopo la bocciatura il modello porta a termine il compito con una prova del successo, quella traccia è
  salvata accanto al fallimento, come per ogni fallimento.
- Il motivo scritto dal modello va nel materiale della correzione, parola per parola.

Il turno di chiusura legge risultati di strumenti, che possono contenere testo arrivato da fuori: sono
recintati come ogni risultato nella conversazione, e l'unico effetto di `learned_report` è togliere
fiducia a una capacità.

## Il giudizio della persona

La scheda «Capacità appresa» nella conversazione ha due pulsanti, **Giusto** e **Sbagliato** (parola e
icona). Sono facoltativi: nessuna risposta non significa niente. Valgono anche dopo, per esempio al ritorno
da una sessione non presidiata. La persona può dirlo anche a parole: la correzione al messaggio dopo è già
riconosciuta (`_note_correction`).

**Giusto.** È contato sulla versione e mostrato nell'elenco. Annulla una bocciatura del modello per la
stessa esecuzione: il giudizio della persona vale più di quello del modello. Non sostituisce la prova in
codice.

**Sbagliato.** Subito: l'esecuzione è segnata `judged_wrong` e il modello di frase usato perde l'esecuzione
diretta. Poi serve sapere come e perché:

- la persona può scriverlo accanto al pulsante, o averlo già detto nella conversazione;
- se non l'ha detto, o se dal testo non si capisce quale parte era sbagliata, il modello della
  conversazione lo chiede, con una sola domanda;
- il modello riporta la risposta con `learned_report`, indicando la parte e tenendo le parole della persona.

Da lì la correzione, secondo la parte:

| Cosa era sbagliato | Cosa succede |
|---|---|
| non doveva partire | la richiesta diventa un esempio negativo di quel modello di frase (un caso `match` negativo in più); se il modello di frase non la distingue, perde l'esecuzione diretta per sempre. Solo codice |
| un valore riconosciuto male | la richiesta e il valore giusto diventano un caso di test del riconoscitore; se non si distingue, come sopra. Solo codice |
| un passo o il risultato | parte subito la correzione della ricetta (`repair.py`), senza aspettare la soglia dei fallimenti: riceve l'esecuzione, le parole della persona, e ciò che il modello ha fatto dopo, se c'è. Valgono le stesse regole di accettazione |
| solo questa volta | è annotato, niente cambia |

La versione che esce dalla correzione è `trial` come ogni versione corretta.

## Costo

Un turno di modello per ogni esecuzione di una ricetta. `runs.jsonl` ne tiene token e durata: è il numero
che dice quanto una capacità fa risparmiare davvero ([convenienza.md](convenienza.md)).
