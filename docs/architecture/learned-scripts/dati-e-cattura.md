# Capacità apprese: dati e cattura

Parte del piano in [index.md](index.md).

## Dove stanno i file

Tutto nella cartella dati dell'utente, una cartella per capacità. Cancellare la cartella cancella tutto ciò
che la riguarda.

```
<dati utente>/learned/
  settings.json                 interruttore e opzioni
  traces/<firma>/<esito>.json   tracce non ancora diventate una capacità
  <id>/
    capability.json             la capacità: stato, descrizione, parametri, inneschi, contatori
    recipe.json                 la ricetta della versione in uso
    versions/<n>.json           le versioni precedenti (le ultime 10)
    traces/<esito>.json         le tracce da cui è nata e quelle arrivate dopo
    tests.json                  i casi di test
    selftest.json               l'ultimo esito dei test
    runs.jsonl                  una riga per esecuzione
```

Una capacità nata in un progetto della scheda Agent porta il campo `project` (il percorso) ed è cercata solo
lì; una nata nella Chat vale ovunque. La persona può cambiare l'ambito dall'elenco.

Più sessioni usano la stessa libreria: ogni scrittura è atomica (`lessons.write_atomic`) sotto
`audit.file_lock`; `runs.jsonl` è solo in aggiunta e i contatori si calcolano da lì.

## La capacità

| Campo | Significato |
|---|---|
| `id`, `version` | identificativo stabile; la versione cresce a ogni modifica della ricetta |
| `status` | vedi sotto |
| `title`, `description` | per l'elenco e per la ricerca; passano `inject_screen` come le lezioni |
| `project` | vuoto: ovunque |
| `params` | nome, etichetta, tipo, obbligatorio, da dove viene (richiesta, espressione, risultato di un passo) |
| `triggers` | i modelli di frase che la fanno partire, con le richieste d'esempio e quante volte ognuno è stato visto |
| `tools` | per ogni strumento usato: nome e firma (hash di schema degli argomenti, classe di effetto, `outward`) |
| `kind` | `capability`, o `block`: senza modelli di frase, usata da altre ricette e dal modello ([blocchi.md](blocchi.md)) |
| `worth` | la scheda di convenienza: misure, verdetto, motivo, e se il verdetto l'ha scelto la persona ([convenienza.md](convenienza.md)) |
| `provenance` | per ogni traccia: sessione, turno, identificativo dell'esito, data, prova del successo |
| `origin` | `learned`, `repaired` (corretta dal modello), `edited` (modificata a mano) |
| `note` | la riga del modello su cosa è cambiato nell'ultima correzione |

I tipi dei parametri sono quelli di `personal_skills/values.py` (testo, numero, data, data e ora, scelta,
lista, percorso, sì/no) più `phone`, `email` e `url`, ognuno con il suo riconoscitore e la sua validazione.

### Stati

| Stato | Viene offerta | Come ci si arriva | Come se ne esce |
|---|---|---|---|
| `draft` (bozza) | no | meno tracce del necessario, o test non superati | tracce sufficienti e test superati |
| `active` (attiva) | sì | test superati | sospensione, errori, strumento cambiato, modifica |
| `suspended` (sospesa) | no | la persona l'ha spenta | la persona la riaccende |
| `quarantined` (ferma per errori) | no | fallimenti ripetuti | correzione verificata, o la persona |
| `stale` (da riverificare) | no | è cambiata la firma di uno strumento che usa | test di nuovo superati, o correzione |
| `trial` (in prova) | no | versione nuova da correzione o da modifica, non ancora confermata da un'esecuzione vera | conferma, vedi [fiducia-ed-errori.md](fiducia-ed-errori.md) |

## La ricetta

```json
{"steps": [
  {"n": 1, "tool": "phone_call",
   "arguments": {"number": "{{number}}", "purpose": "{{purpose}}"},
   "capture": {"call_id": "$.call_id"},
   "expect": {"$.status": "calling"},
   "from": ["out_3fa2:4", "out_9c1b:2", "out_77de:3"]}
 ]}
```

- `arguments`: valori fissi, `{{parametro}}`, `{{steps.N.nome}}` (un valore estratto da un passo
  precedente), o un'espressione di `personal_skills/expressions.py` (date e formati).
- `capture`: un percorso nel risultato JSON, o un'espressione regolare sul testo.
- `expect`: cosa deve valere nel risultato perché il passo sia riuscito. Senza `expect` vale solo che lo
  strumento non abbia dato errore.
- `from`: i passi delle tracce da cui questo passo viene. Un passo senza origine in una traccia riuscita
  non è accettato, salvo che lo scriva la persona a mano.

Al posto di `tool` un passo può avere `use`, con un blocco e la sua versione ([blocchi.md](blocchi.md)).

Un passo fallito ferma la ricetta. Non c'è «in caso di errore prova altro».

## Cattura delle tracce

Un `TraceRecorder` sta accanto al `Recorder` delle lezioni: creato in `AgentLoop._begin_learning`, riceve
gli eventi da `_emit`, chiude in `_end_learning`. Come le lezioni non registra i sotto-agenti, i compiti
laterali e le conversazioni di sola domanda. Con l'interruttore generale spento non viene creato.

Per ogni chiamata tiene, a differenza del `Recorder`:

- nome, argomenti interi, risultato (fino a un tetto, con il JSON letto quando c'è), esito, decisione;
- classe di effetto, `outward`, firma dello strumento in quel momento;
- se la chiamata ha fatto una domanda alla persona, e la risposta;
- lo stato della conversazione al momento della chiamata: livello dei permessi, se c'era qualcuno, se era
  entrato contenuto esterno (`untrusted_since_user`);
- per le chiamate fatte da `run_script` (eventi con `script` e `parent`): le singole chiamate, che sono
  passi come gli altri.

E per il compito intero: quanti turni di modello è costato, i token scritti e di ragionamento, la durata.
Sono i numeri della scheda di convenienza ([convenienza.md](convenienza.md)); per una firma con verdetto
`no` restano solo questi, senza argomenti (`traces/<firma>/worth.json`).

I segreti sono mascherati prima di scrivere (`secrets.mask_secrets`, `lessons.scrub`). Se la maschera ha
toccato un argomento di un passo utile, la traccia non insegna: una ricetta non contiene segreti.

Non insegnano, perché il lavoro è opaco: `run_code` e il Python libero di `run_script` fuori dalle chiamate
agli strumenti.

### Quando una traccia viene tenuta

Tutte queste condizioni, verificate dal codice:

1. l'esito del compito è `done` (`lessons.result_for`);
2. c'è una **prova del successo** (sotto);
3. almeno un passo utile cambia qualcosa (non è `PURE`): una sequenza di sole letture non è un'azione;
4. la richiesta è della persona, o un ordine di un programma o di un piano scritto da lei
   (`provenance.ORDERS`); mai il testo di un'altra conversazione o una nota dell'harness;
5. il messaggio successivo della persona non è una correzione. La traccia resta «in attesa» finché arriva
   il messaggio dopo o la conversazione resta ferma; l'esito `corrected` che `_note_correction` già scrive
   la cancella.

Un compito fallito, fermato, abbandonato o bloccato non lascia nessuna traccia, nemmeno in bozza. Dentro un
compito riuscito le chiamate fallite restano nella traccia: servono a distinguere i tentativi dai passi
utili, e non diventano mai passi della ricetta.

Le tracce che non arrivano al numero necessario scadono (proposta: 30 giorni) e per ogni firma se ne tengono
le più recenti (proposta: 5).

## Prova del successo

Il successo è deciso da `witness.py`, una tabella di controlli in codice per famiglia di strumenti. Il
testo finale del modello non conta mai.

| Prova | Cosa guarda | Esempi |
|---|---|---|
| `id_state` | il risultato JSON ha un identificativo e uno stato finale di successo | chiusura di una chiamata con stato concluso e trascrizione; strumenti MCP con risultato strutturato |
| `file` | il file nominato negli argomenti esiste dopo la chiamata, è nuovo o cambiato, non è vuoto | `write_file`, `docx_create`, `publish_output_file` |
| `http` | lo strumento riporta uno stato 2xx | strumenti che fanno una richiesta e ne danno lo stato |
| `declared` | strumento MCP: `isError` falso e risultato conforme al suo `outputSchema` | server con schema del risultato |
| `exit` | codice di uscita 0 di un comando | vale solo insieme a un'altra prova dello stesso passo |

Regole:

- La prova si cerca sull'ultimo passo utile del compito, non su un passo qualunque.
- Uno strumento senza una riga nella tabella può essere un passo intermedio ma non può chiudere una traccia.
  Nessuna misura significa «non si sa», quindi non si impara.
- Un comando di shell con il solo codice di uscita 0 non basta: serve anche un file creato o un risultato
  con identificativo e stato.
- La tabella si allarga uno strumento alla volta, ognuno con il suo test.

Dopo i passi il compito passa sempre al modello della conversazione, che può continuarlo (una telefonata si
compone con una ricetta ma si conduce con il modello): la prova del compito arriva alla fine del turno. Gli
esiti sono tenuti separati: `script_ok` (tutti i passi riusciti) e `task_ok` (prova del compito).

## Una riga di esecuzione

`runs.jsonl`: data, sessione, turno, versione, come è partita (`direct`, `model`, `block`), parametri
(mascherati), per ogni passo esito e durata, `script_ok`, `task_ok`, la prova trovata, e in caso di
fallimento: numero del passo, argomenti risolti, testo esatto dell'errore, categoria (`tool_error`,
`expect`, `param`, `refused`, `stopped`, `corrected`, `reviewed`, `judged_wrong`). In più, per il turno di
chiusura: token, durata, se il modello ha aggiunto o rifatto passi, la sua bocciatura con il motivo; e il
giudizio della persona con le sue parole ([revisione-e-giudizio.md](revisione-e-giudizio.md)). Da qui
vengono i contatori dell'elenco: usi, riusciti, falliti, giudizi, risparmio vero, ultimo uso.
