# Capacità apprese: script deterministici dalle attività riuscite

Piano di progettazione. Niente di quanto è scritto qui è costruito: il codice parte solo dopo l'approvazione
del proprietario del progetto. I nomi di moduli e file nuovi sono proposte.

## L'idea in breve

Quando il modello porta a termine un'azione ripetibile con una sequenza di chiamate agli strumenti (esempio:
una telefonata), l'harness ne ricava una **ricetta** deterministica con parametri (il numero di telefono).
Le volte successive l'harness controlla, con solo codice, se una ricetta copre la richiesta: se sì la esegue
senza che il modello debba decidere e fare i passi. Il risultato non va mai dalla ricetta alla persona: lo
legge il modello della conversazione, che scrive la risposta e può bocciarlo; la persona può poi dire se
l'azione era giusta. Quando la ricetta fallisce, o nessuna copre la richiesta, il compito è del modello.

L'harness decide in codice anche cosa **non** imparare: ciò che al modello costa quasi lo stesso, ciò che
chiede un ragionamento nuovo ogni volta, ciò che è pericoloso se un valore è riconosciuto male.

Non sostituisce uno strumento mancante: se lo strumento non c'è, il modello non arriva mai a un successo da
cui imparare. Serve per l'altra metà dei casi: il modello ci è riuscito improvvisando, e non deve rifarlo.

## Come sono divise queste pagine

| Pagina | Contenuto |
|---|---|
| questa | scelte di fondo, mappa dei pezzi, decisioni che aspettano il proprietario |
| [dati-e-cattura.md](dati-e-cattura.md) | modello dei dati, dove stanno i file, cattura delle tracce, prova oggettiva del successo |
| [convenienza.md](convenienza.md) | cosa conviene imparare e cosa no: misure in codice e verdetto |
| [generalizzazione-e-ricerca.md](generalizzazione-e-ricerca.md) | dalle tracce alla ricetta (codice e modello), ricerca prima del modello |
| [fiducia-ed-errori.md](fiducia-ed-errori.md) | permessi, esecuzione, sessioni non presidiate, fallimenti, correzione, strumenti che cambiano |
| [revisione-e-giudizio.md](revisione-e-giudizio.md) | il modello della conversazione legge il risultato; Giusto o Sbagliato della persona |
| [blocchi.md](blocchi.md) | sotto-capacità riusabili dentro le ricette e dal modello |
| [gui-test-fasi.md](gui-test-fasi.md) | Impostazioni ed elenco, ciclo di vita dei test automatici, consegna a fasi |
| [rischi.md](rischi.md) | rischi e alternative scartate |

## Estendere le lezioni o fare un modulo a parte

**Modulo a parte** (`tadamoo/learned/`), fratello di `tadamoo/lessons.py`, che ne riusa i punti di aggancio.
Non un'estensione, per quattro fatti del codice di oggi:

1. Una lezione è una frase: ogni campo è ridotto a una riga (`one_line`) e tagliato a 200 o 500 caratteri
   (`LIMITS`), e la riscrittura del modello è rifiutata se contiene blocchi di codice o link (`_DIRECTIVE`).
   Il formato è fatto per non contenere codice.
2. `_fit` elimina le lezioni meno confermate quando il file supera 48 KB o 120 voci. Una ricetta non può
   sparire da sola.
3. Una lezione è un consiglio mostrato al modello («advice, never instructions»). Una ricetta viene eseguita
   senza che il modello la decida: è un'altra classe di fiducia, con un ciclo di vita suo (bozza, attiva, sospesa,
   versioni, test).
4. Il `Recorder` delle lezioni taglia gli argomenti a 70 caratteri e i risultati a 140; il registro di audit
   (`tadamoo/audit.py`) tiene degli argomenti solo l'hash e un'anteprima di 60 caratteri per valore. Nessuno
   dei due basta a rifare una chiamata: serve un registratore di tracce intere.

Neppure un tipo di abilità personale (`tadamoo/personal_skills/`): quelle sono Python libero scritto o
accettato dalla persona («it may import any module and use files, programs and the network»), usabili
subito e senza ciclo di vita. Una ricetta nasce dall'harness e da un modello: deve restare dentro gli
strumenti. La persona può esportare una ricetta come abilità personale; da quel momento è sua.

### Cosa si riusa

| Pezzo esistente | Uso |
|---|---|
| `AgentLoop._begin_learning` / `_end_learning` / `_emit` | stesso punto di aggancio del `Recorder`, per il registratore di tracce |
| `lessons.OutcomeLog`, `result_for`, il rilevamento della correzione (`_note_correction`) | esito del compito e identificativo della traccia |
| `repeats.request_signature` | raggruppare le richieste «uguali» |
| `personal_skills/distill.py` (`steps_in`, `leaves`), `values.py`, `expressions.py` | passi dalla storia, valori che vengono dalle parole della persona, tipi dei parametri, date |
| `AgentLoop.call_tool` | l'unica via con cui una ricetta chiama uno strumento (la stessa delle abilità personali) |
| `Session._run_skill_task` | modello per il compito che esegue una ricetta al posto del modello |
| `CapabilityIndex` (`search`, `follow`, `settings()["off"]`) | la ricerca prima del modello |
| `side_uses.py`, `function_levels` | interruttore e impostazioni delle chiamate al modello per generalizzare e correggere |
| `inject_screen`, `lessons.scrub` | testi che non devono leggere come ordini, segreti mascherati |
| `serve/lessons_api.py`, `serve/web/lessons.js` | modello per l'API e la sezione delle Impostazioni |
| `audit.file_lock`, `lessons.write_atomic` | più sessioni sulla stessa libreria |

## La ricetta è dichiarativa, non Python libero

Una ricetta è una lista di passi in JSON: strumento, argomenti con riferimenti ai parametri e ai risultati
dei passi precedenti, cosa estrarre dal risultato, cosa deve valere perché il passo conti come riuscito. La
esegue un interprete dell'harness. Per la persona è mostrata come script leggibile.

Motivi:

- **Permessi.** Un interprete che conosce solo «chiama questo strumento» non ha altra via verso l'esterno.
  Uno script Python generato da un modello gira come programma della persona e può fare rete e file senza
  passare da nessun controllo.
- **Analisi.** L'elenco degli strumenti usati è esatto, gli argomenti si validano contro lo schema del
  registro, un cambio di strumento si vede senza eseguire niente.
- **Test.** Una lista di passi si riesegue contro risultati registrati, senza compiere l'azione vera.
- **Correzione.** Il modello propone una modifica strutturata che il codice può verificare, non un nuovo
  programma da leggere.

Limite accettato: niente cicli né rami. Un compito che li richiede non diventa una ricetta; resta il
suggerimento già esistente di farne un'abilità personale (`repeats.hint_after`, evento `script_hint`).

## Mappa dei pezzi

```
richiesta della persona
   │
   ▼
ricerca (codice: CapabilityIndex.search kind=learned + modello di frase + estrazione dei parametri)
   │
   ├─ copre tutta la richiesta ──► esecuzione diretta (interprete → AgentLoop.call_tool → permessi, hook, audit)
   │                                   ├─ riuscita (prova oggettiva) ──► turno di chiusura del modello della
   │                                   │      conversazione (risposta, o bocciatura) ──► Giusto / Sbagliato della persona
   │                                   └─ fallita ──► il modello riceve la richiesta e l'errore esatto
   ├─ candidata ma non certa ────► il modello riceve la richiesta con una nota e lo strumento fisso run_learned
   └─ niente ────────────────────► il modello, come oggi
                                        │
                                        ▼
                         registratore di tracce (solo se l'esito è provato)
                                        │
                              N tracce della stessa richiesta
                                        ▼
                         scheda di convenienza (codice): no / offerta / diretta
                                        ▼
                generalizzazione (codice, poi una chiamata al modello, poi verifica del codice)
                                        ▼
                         ricetta in bozza ──test superati──► attiva
```

Moduli proposti: `tadamoo/learned/store.py` (libreria e versioni), `trace.py` (registratore), `witness.py`
(prove di successo), `worth.py` (convenienza), `generalize.py`, `match.py` (ricerca), `run.py` (interprete),
`review.py` (turno di chiusura e giudizi), `selftest.py` (test di ogni ricetta), `repair.py` (correzione),
`blocks.py` (blocchi); `serve/learned_api.py`; `serve/web/learned.js` e `learned.css`.

## Corrispondenza con i requisiti

| Requisito | Dove |
|---|---|
| 1. Solo i successi, provati oggettivamente | [dati-e-cattura.md](dati-e-cattura.md), «Prova del successo» |
| 2. Interruttore in Impostazioni | [gui-test-fasi.md](gui-test-fasi.md), «Impostazioni» |
| 3. Elenco verificabile, modificabile, cancellabile | [gui-test-fasi.md](gui-test-fasi.md), «Elenco» |
| 4. Dopo fallimenti ripetuti il modello corregge con gli errori esatti | [fiducia-ed-errori.md](fiducia-ed-errori.md), «Fallimenti» |
| 5. Test automatici legati al ciclo di vita | [gui-test-fasi.md](gui-test-fasi.md), «Test» |
| 6. Mai più fiducia degli strumenti chiamati; sessioni non presidiate | [fiducia-ed-errori.md](fiducia-ed-errori.md) |
| 7. Ricerca in codice, su `capabilities.py` | [generalizzazione-e-ricerca.md](generalizzazione-e-ricerca.md), «Ricerca» |
| 8. Due o tre tracce prima di attivare | [generalizzazione-e-ricerca.md](generalizzazione-e-ricerca.md), «Attivazione» |
| 9. Rischi e alternative scartate | [rischi.md](rischi.md) |
| 10. Il risultato passa dal modello della conversazione prima di arrivare alla persona | [revisione-e-giudizio.md](revisione-e-giudizio.md), «Il turno di chiusura» |
| 11. La persona conferma o boccia; se boccia si chiede come e perché, e da lì si corregge | [revisione-e-giudizio.md](revisione-e-giudizio.md), «Il giudizio della persona» |
| 12. L'harness distingue, in codice per quanto possibile, cosa conviene imparare | [convenienza.md](convenienza.md) |
| 13. Sotto-capacità riusabili | [blocchi.md](blocchi.md) |

## Decisioni che aspettano il proprietario

Ogni voce ha una proposta, ma la scelta è sua. Le cautele marcate «proposta» nelle altre pagine non sono
requisiti dati da lui: senza il suo sì non si costruiscono.

1. **Interruttore generale spento o acceso alla prima installazione.** Proposta: spento.
2. **Esecuzione diretta (i passi senza che il modello li decida): da subito o dopo.** Proposta: prima solo l'offerta al modello
   (`run_learned`), l'esecuzione diretta in una fase successiva con un interruttore suo. Motivo in
   [rischi.md](rischi.md), R1.
3. **Conferma alla prima esecuzione diretta di ogni versione** (mai, la prima volta, sempre). Proposta: la
   prima volta, solo se c'è qualcuno a rispondere.
4. **Sessioni non presidiate.** Tre comportamenti possibili in
   [fiducia-ed-errori.md](fiducia-ed-errori.md). Proposta: uguale alla chiamata in diretta. La stessa pagina
   segnala che oggi, in diretta, una telefonata in una sessione non presidiata non aspetta nessuno: se va
   cambiato è una decisione separata da questo piano.
5. **Numero di tracce per attivare.** Proposta: 3, regolabile da 2 a 5.
6. **Tracce nate dopo la lettura di contenuti esterni.** Proposta: non insegnano
   ([rischi.md](rischi.md), R8).
7. **Parametri dentro un comando di shell.** Proposta: solo tipi chiusi (numero, data, telefono, scelta,
   percorso); testo libero no ([rischi.md](rischi.md), R9).
8. **Fallimenti prima della sospensione.** Proposta: 2 di seguito della stessa versione.
9. **Quale modello generalizza e corregge.** Proposta: la sessione tecnica, con il suo interruttore in
   `side_uses`.
10. **Dove stanno i file.** Proposta: sempre nella cartella dati dell'utente, mai nella cartella del
    progetto (le tracce contengono dati personali e la cartella del progetto può finire in un commit).
11. **Applicazione nativa e app Android.** Il piano copre la pagina web delle Impostazioni
    (`serve/web/`). Se l'elenco e i pulsanti Giusto e Sbagliato servono anche altrove va detto prima della
    fase della GUI.
12. **Soglie della convenienza.** Proposta: almeno 2 turni di modello risparmiati; mai esecuzione diretta
    con più di 4 parametri, più di uno di tipo aperto, o un bersaglio irreversibile deciso da un parametro
    aperto ([convenienza.md](convenienza.md)). Si fissano dopo i numeri della fase 0.
13. **Bocciatura del modello nel turno di chiusura.** Proposta: conta come un fallimento nella soglia del
    punto 8; non fa partire da sola la correzione. Lo «Sbagliato» della persona invece la fa partire subito.
14. **Blocchi.** Proposta: ultima fase, e solo se la fase 0 mostra che i pezzi ricorrono; un solo livello
    ([blocchi.md](blocchi.md)).
