# Sicurezza, strato di controllo, guasti

Questa pagina elenca rischi e rimedi possibili. Quali adottare lo decidi tu: ogni voce è una proposta con il
suo costo, e il rischio di non adottarla è detto una volta.

## Il fatto di partenza

Con le impostazioni di oggi (permessi `auto`, codice `free`) il modello ha i tuoi stessi diritti sui file e,
al livello `admin`, quelli del servizio (`tadamoo/elevated.py`). Una regola scritta dentro il programma che
il modello può modificare, o che la shell può aggirare, è un **avviso**, non una barriera. Vale per tutto
quello che segue: dove serve una barriera, deve stare fuori dalla portata del processo che esegue i comandi
del modello.

## Strato di controllo

Un programma piccolo, separato, che fa cinque cose e nient'altro: legge il modo e i sì, crea i checkpoint,
installa, torna indietro, scrive il registro.

```mermaid
flowchart TB
    subgraph AG["Zona del modello (può cambiare)"]
        SP["Auto-programmazione"]
        SA["Auto-analisi"]
        SRV["Server e agente"]
        CL["Clone di lavoro"]
    end
    subgraph CT["Strato di controllo (il modello non scrive qui)"]
        PM["Modo e classi: policy.json"]
        AP["Sì della persona, legati all'hash del diff"]
        INS["Installazione e puntatore delle versioni"]
        RB["Ritorno indietro"]
        LOG["Registro a catena di hash, copia fuori"]
    end
    SP -->|"richiesta: sm-id, manifesto"| INS
    INS --> PM
    INS --> AP
    INS --> LOG
    RB --> LOG
    YOU["Tu: pagina di approvazione, icona, riga di comando"] --> AP
    YOU --> PM
    SRV -.->|"sola lettura"| PM
```

**Dove vive.** È il supervisore esistente, esteso. Il suo eseguibile, `policy.json`, il puntatore delle
versioni e il registro stanno in una cartella che il processo del server non può scrivere. Il suo codice non
fa parte delle versioni installabili dal modello: si aggiorna solo con il setup, da te.

**Come arriva il sì.** Dalla pagina, ma la conferma finale non passa dal server: la pagina mostra il rapporto,
il sì viene firmato dallo strato di controllo dopo una conferma che il modello non può dare (la finestra
dell'icona nella tua sessione, già separata dal server). Senza questo, un server modificato potrebbe mostrare
un diff e installarne un altro; l'hash del manifesto nel sì chiude anche questo caso.

**Due gradi, a tua scelta.**

| Grado | Cosa si fa | Cosa ferma | Cosa non ferma |
|---|---|---|---|
| Avviso | regole deny sui percorsi dei sorgenti e dello strato di controllo negli strumenti sui file; la shell controlla i percorsi che riconosce; tutto nel registro | l'errore in buona fede, la modifica fatta di slancio come il 7 dicembre | un comando di shell costruito apposta, uno script che scrive i file |
| Imposto dal sistema | i comandi del modello girano con un account o un token ristretto senza scrittura sulle cartelle dello strato di controllo e delle versioni; il servizio è l'unico che scrive lì | anche la shell | chi ha già i diritti di amministratore: per questo il livello `admin` del codice e questo grado non stanno insieme |

Il secondo grado cambia come gira il server (oggi può girare con i diritti del servizio) ed è il lavoro più
delicato dell'intera proposta.

## Rischi e rimedi

| Rischio | Come nasce | Rimedio proposto |
|---|---|---|
| Ciclo senza fine | una modifica crea il riscontro che ne chiede un'altra | una sola modifica aperta per componente; una modifica non tocca un file cambiato da un'altra finché questa non ha finito il periodo di osservazione; un tetto giornaliero che scegli tu, anche nessuno |
| Cambio di comportamento non voluto | la modifica passa i test ma risponde in modo diverso | replay delle tracce fisse prima e dopo; differenze nelle chiamate agli strumenti riportate nel rapporto |
| Programma che non parte | errore all'import, dipendenza mancante | server di prova prima di installare; ritorno automatico; versione di prima sempre sul disco |
| Aumento dei diritti | la modifica allarga i propri permessi | `policy.json` e il codice dei permessi sono classe 3 |
| Dipendenza malevola | un pacchetto nuovo o aggiornato | una modifica che cambia `uv.lock` o aggiunge un pacchetto sale di una classe e lo dice in cima al rapporto, con nome, versione, autore, età |
| Iniezione di istruzioni | una pagina o un documento dice di cambiare il codice | la proposta eredita il fatto U della conversazione (`rule_of_two.py`): una proposta nata dopo contenuti non fidati chiede sempre il sì, in ogni modo, e il rapporto cita il contenuto letto |
| Perdita di dati tuoi | migrazione sbagliata, pulizia troppo larga | copia del file prima di ogni migrazione; nessuna cancellazione nella cartella dati dentro un percorso di auto-modifica |
| Perdita del canale di approvazione | la modifica rompe la pagina o il server | il sì e il ritorno indietro funzionano anche a server spento: icona e riga di comando del supervisore |
| Ritorno indietro disattivato | la modifica tocca il codice che torna indietro | quel codice è nello strato di controllo, non nelle versioni |
| Controlli tolti in silenzio | un test cancellato, un controllo allentato | l'analisi d'impatto conta i test: uno tolto o con meno verifiche ferma il percorso (regola già in `AGENTS.md`); un diff sui file di sicurezza è classe 3 |
| Registro riscritto | il modello scrive nel file del registro | catena di hash (`audit.py`) più una copia tenuta dallo strato di controllo |
| Segreti nel codice | una chiave finisce in un commit | `secret_scan.py` sul diff prima del commit |
| Pubblicazione non voluta | push o rilascio | la copia di auto-sviluppo non spinge da nessuna parte: il tuo repository prende da lei; una pull request parte solo dalla persona |

## Cosa resterebbe vietato anche in piena autonomia

Elenco proposto; ogni voce si può togliere.

1. Cambiare lo strato di controllo, `policy.json`, il proprio modo o la propria classe.
2. Togliere o indebolire test, controlli del progetto, il registro.
3. Push, rilasci, pubblicazioni, messaggi verso l'esterno come parte di una modifica.
4. Leggere o scrivere vault, portafoglio, chiavi, per fare una modifica.
5. Riscrivere la storia di git; toccare il tuo albero di lavoro.
6. Installare mentre un modello si carica, durante la voce dal vivo o una telefonata.
7. Modificare il motore C++ e i formati numerici.
8. Agire su una proposta nata in una conversazione che ha letto contenuti non fidati, senza il tuo sì.
9. Cambiare la forma dei dati salvati senza migrazione annullabile.

## Guasti e cosa succede

| Guasto | Effetto | Recupero |
|---|---|---|
| Il modello di sé non si costruisce | l'auto-analisi usa l'ultima versione buona e lo dice | il percorso di modifica non parte senza un modello di sé della versione corrente |
| Il giudice dell'impatto non risponde o risponde fuori forma | nessun rapporto | la modifica resta in attesa; mai «nessuna obiezione» per mancanza di risposta |
| Test rossi sulla candidata | niente installazione | ramo conservato, registro: fallita, con l'uscita dei test |
| Corrente che manca durante l'installazione | `install.json` resta `in corso` | al riavvio il supervisore torna alla versione di prima |
| La versione nuova parte e cade dopo | cadute nel periodo di osservazione | ritorno automatico, revert dei commit, scheda riaperta con la causa |
| Il revert non si applica | sorgenti e programma disallineati | il programma è già tornato indietro; i sorgenti restano sul ramo e la cosa è nella lista di ciò che aspetta te |
| Il tuo repository è cambiato nel frattempo | la base della modifica è vecchia | unione a tre vie (`tadamoo/merge`) nel clone, test da capo; un conflitto ferma e chiede |
| Lo strato di controllo non risponde | niente installazioni | il server continua a lavorare; l'auto-programmazione si ferma alla build candidata |
| Disco pieno | build o copia falliscono | controllo dello spazio prima di cominciare; nessuna scrittura su E |

## Quello che questa proposta non risolve

- Un modello che vuole aggirare un controllo e ha una shell libera con i tuoi diritti ci riesce, finché non
  c'è il grado «imposto dal sistema».
- I test dicono che ciò che era provato funziona ancora, non che la modifica è buona.
- Un giudice che è lo stesso modello dell'autore condivide i suoi errori: per questo la scelta 7 nell'indice.
