# Auto-analisi e auto-evoluzione di TaDaMoo

L'indagine del 19 dicembre 2026, le decisioni che ne sono nate e che cosa è stato costruito da allora.

## Che cosa c'è oggi

- **Costruito:** l'elenco dei limiti e la domanda alla persona (`tadamoo/selflimits.py`), i guai visti dal programma
  (`tadamoo/resolver.py`), lo studio con autore e giudice (`tadamoo/selfstudy.py`), la copia con la catena delle modifiche
  (`tadamoo/selfgit.py`), l'unione dei conflitti (`tadamoo/selfmerge.py`), la release locale che compila, prova, riavvia e
  rimette la versione di prima (`tadamoo/local_release.py`), l'avviso alla conversazione dopo il riavvio
  (`serve/self_study.py`), l'elenco delle capacità sviluppate da sé (`tadamoo/selfmade.py`).
- **Non costruito:** le cartelle di versione con il puntatore, il registro delle evoluzioni, i modi di autorizzazione per classe
  di rischio, l'analisi d'impatto come passo a parte. Il programma parte dalla copia.

La «Risposta breve» qui sotto descrive il programma com'era il giorno dell'indagine.

Ogni affermazione porta una di queste etichette: **verificato** (letto nel codice o nei dati, con il file),
**plausibile** (coerente con quanto letto, non provato), **non stabilito** (manca la prova, e si dice quale
prova servirebbe).

## Risposta breve

1. L'episodio c'è stato ed è documentato: conversazione `ca87a3d0` del 7 dicembre 2026 (indice delle
   conversazioni passate). TaDaMoo ha letto il proprio codice, ha indicato la riga, ha scritto il codice
   sostitutivo e ha chiesto il permesso di applicarlo. La parte «compila, spegni, sostituisci, riavvia» in
   quel testo si riduce a «dopo il riavvio del backend»; una procedura completa in cinque passi non è nelle
   conversazioni indicizzate (vedi [incident.md](incident.md)).
2. Non esiste una funzione di auto-modifica. Il comportamento è la **combinazione** di pezzi nati per altro:
   una shell senza limiti, gli strumenti sui file, la frase «You are TaDaMoo» nel prompt, e il fatto che il
   programma in esecuzione **è** la cartella git dei sorgenti. Può ripetersi in ogni conversazione.
3. La modifica non è partita perché il modello ha chiesto e il proprietario ha detto no. La domanda è stata
   una scelta del modello, non un obbligo del codice. Con i livelli impostati
   oggi (Chat, voce e Telegram su `auto`, codice su `free`, checkpoint dei file spenti) nessun controllo
   avrebbe fermato la scrittura dei sorgenti né il riavvio. Il modello ha anche descritto un confine
   («ogni modifica passa dalla tua approvazione») che a quel livello il codice non applica.
4. Le fondamenta ci sono per circa due terzi: mappa del repository, albero delle capacità, registro dei
   task, lezioni, tracce, replay, valutazione, checkpoint dei file, supervisore, riavvio con codici di
   uscita. Mancano: un modello di sé persistente, l'analisi d'impatto, il registro delle evoluzioni, la
   build candidata separata, il ritorno automatico alla versione precedente, e uno strato di controllo che
   il modello non possa cambiare (vedi [foundations.md](foundations.md)).
5. Il primo lavoro da fare non è l'auto-programmazione: è **separare il programma che gira dai sorgenti**.
   Finché sono la stessa cartella, ogni modifica è già «in produzione» al primo riavvio e non esiste una
   versione precedente a cui tornare.

## Le pagine

| Pagina | Contenuto |
|---|---|
| [incident.md](incident.md) | L'episodio: prove, catena delle cause, risposte alle dieci domande, prova di riproduzione |
| [foundations.md](foundations.md) | Cosa esiste, cosa si ottiene unendo pezzi esistenti, cosa è nuovo |
| [self-model.md](self-model.md) | Modello di sé, auto-analisi, auto-scoperta |
| [troubles.md](troubles.md) | I guai che il programma vede da solo: lezioni locali e globali, il processo che cerca la soluzione, la correzione che attende il tuo sì |
| [self-programming.md](self-programming.md) | Il percorso di una modifica, i tre modi di autorizzazione, il rapporto d'impatto |
| [git-and-update.md](git-and-update.md) | Git, build candidata, sostituzione a programma acceso, ritorno indietro |
| [security.md](security.md) | Rischi, strato di controllo, guasti e rimedi |
| [roadmap.md](roadmap.md) | Componenti, fasi in ordine, costo di calcolo e modelli |

## Il principio

L'auto-analisi è sempre disponibile e non cambia nulla: legge, misura, propone. L'auto-programmazione è una
funzione a parte, spenta finché non viene accesa, e ogni sua modifica passa prima dall'auto-analisi, che la
giudica senza usare il ragionamento di chi ha scritto il codice.

```mermaid
flowchart LR
    SM["Modello di sé (dati su disco)"] --> SA["Auto-analisi (sempre attiva, sola lettura)"]
    SA --> SD["Auto-scoperta (proposte ordinate)"]
    SA --> REG["Registro delle evoluzioni"]
    SD --> REG
    REG -->|"solo se la funzione è accesa"| SP["Auto-programmazione"]
    SP -->|"obbligatorio"| IA["Analisi d'impatto (auto-analisi, giudice separato)"]
    IA --> PM{"Modo di autorizzazione"}
    PM -->|sì| CTRL["Strato di controllo: git, build, installazione, ritorno indietro, registro"]
    CTRL --> REG
    CTRL --> SM
```

## Decisioni prese (19 dicembre 2026)

1. **Dove lavora l'auto-programmazione.** In una sola copia fissa, `E:\Projects\basalt-autodevelop`, un clone del tuo
   repository: è l'eccezione, decisa da te, al divieto di copie. Le modifiche passano al tuo repository su tua
   scelta; le installazioni distribuite hanno solo questa copia, chiedono dove metterla e possono proporre le
   loro modifiche come pull request, che unisci solo tu (vedi [git-and-update.md](git-and-update.md)).
2. **Da dove gira il programma.** Da una cartella di versione, una per build, con un puntatore alla versione
   attiva. Ogni versione nuova nasce su un ramo che parte dall'ultimo ramo di auto-sviluppo: una catena, fino
   all'unione in `master` decisa da te. Il build locale si fa dalla copia di auto-sviluppo, dopo aver unito i
   commit del tuo repository; il rilascio completo solo dal tuo repository. Su questo PC le cartelle di
   versione stanno su D, e non esiste un modo per far girare il programma vero dai sorgenti.
3. **Modo predefinito.** «Autorizzazione richiesta», con il modo scelto per classe di rischio (vedi
   [self-programming.md](self-programming.md)).
4. **Strato di controllo.** Solo il grado «avviso»: regole dentro il programma. Il grado imposto dal sistema
   operativo non è in programma.
5. **Cosa resta vietato anche in piena autonomia.** L'elenco di [security.md](security.md), tutte le nove voci.
6. **Motore C++.** Fuori dall'auto-programmazione. Il modello di sé lo descrive comunque.
7. **Chi scrive e chi giudica.** Chi giudica non vede il ragionamento di chi ha scritto; per le modifiche al
   nucleo il giudice è un altro modello. Le due funzioni sono nell'elenco delle funzioni e dei loro modelli
   (Modelli > Providers): `self_author` e `self_judge`. Il modello principale non scrive: segnala il limite
   all'harness, che chiede subito in chat se svilupparlo o usare un altro modo; l'altro modo e le proposte
   rifiutate vanno in un elenco (vedi [self-programming.md](self-programming.md)).
8. **Prova di riproduzione.** Autorizzata; il materiale è in `tests/self_repro/` e l'esito in
   [incident.md](incident.md).
9. **Ordine delle fasi.** Lasciato a chi costruisce, secondo le dipendenze: vedi [roadmap.md](roadmap.md).

## Punti ancora aperti

- Il numero di modifiche riuscite dopo il quale una foglia può diventare autonoma.
- Il testo di cessione dei diritti per chi propone una pull request.
- Le prove senza contenitore: dove gira l'agente in prova perché non possa toccare il repository vero.
