# Auto-programmazione: percorso, autorizzazione, rapporto d'impatto

Funzione separata, spenta finché non la accendi. Quando è spenta, i sorgenti di TaDaMoo restano leggibili e
l'auto-analisi continua a funzionare.

## Chi fa cosa

Tre modelli, tre compiti. Deve funzionare con qualunque modello principale, anche leggero: per questo chi
sente il limite non è chi scrive la correzione.

| Chi | Funzione nell'elenco dei modelli | Compito |
|---|---|---|
| Il modello principale (quello della Chat) | `chat`, `executor` | durante un lavoro si accorge che uno strumento manca, è inadatto o è migliorabile, e lo segnala all'harness con uno strumento apposito, prima di aggirarlo; non studia e non scrive |
| L'autore | `self_author` | riceve la segnalazione, studia il codice, scrive la proposta |
| Il giudice | `self_judge` | controlla la proposta prima che arrivi alla persona |

La persona vede la proposta con il codice cambiato e tutta l'analisi, e decide. La funzione si spegne da
un'impostazione: è la scelta sensata con modelli molto leggeri come autore.

**Abilità apprese e codice.** Una cosa che manca TaDaMoo impara già a farla da sé (scrivere il file della
rubrica, per esempio) e la tiene tra le abilità apprese: è la forma leggera di cambiamento, classe 0. Il passo
in più è la promozione: un'abilità appresa che aggira uno strumento mancante è una candidata a diventare lo
strumento vero, e il modello principale la segnala come tale.

**La domanda in chat (deciso il 20 dicembre 2026).** Quando il modello principale segnala un limite, è
l'harness a chiederlo alla persona, subito, nella conversazione: «mi manca questo strumento: lo sviluppo, o uso
un altro modo?».

- **Un altro modo.** Il modello fa la richiesta nell'altro modo e il limite va nell'elenco della persona.
  Finché è nell'elenco non viene più chiesto; tolto dall'elenco, alla prossima occasione viene chiesto di nuovo.
- **Svilupparlo.** Parte lo studio dell'autore, poi il controllo del giudice. Prima di accettare il cambio di
  codice la persona riceve tutta l'analisi e la spiegazione dei cambiamenti. Se rifiuta la proposta, il limite
  va nell'elenco come se avesse scelto l'altro modo.
- **Intanto (deciso il 20 dicembre 2026).** Dopo «svilupparlo» l'harness fa una seconda domanda: «intanto faccio
  questa richiesta nell'altro modo?». Con un sì il modello procede nell'altro modo. Con un no la richiesta resta
  annotata accanto al limite: quando lo strumento nuovo è stato sviluppato, proposto e accettato, TaDaMoo la
  riprova con quello. Un limite già in sviluppo, incontrato di nuovo, fa solo questa seconda domanda.
- **Nessuno a cui chiedere** (un lavoro senza persona davanti). Il limite aspetta nell'elenco e viene chiesto
  alla prossima conversazione che lo incontra.

**Nel codice.** `tadamoo/selflimits.py`: lo strumento `self_report_limit` (tipo: manca, non adatto,
migliorabile; cosa serve; lo strumento; l'altro modo possibile), una riga nel blocco «what you are» del prompt
e la domanda di tipo `self_limit`, che la Chat mostra con i due bottoni. Le righe vanno in
`<dati>\self\limits.jsonl`, un file a cui si aggiunge soltanto; quelle dello stesso limite si sommano.
L'interruttore è in Impostazioni > Memorie > Lezioni, acceso finché non lo spegni (la scelta resta in un file: vale al riavvio
e in ogni conversazione), e vale per le conversazioni avviate dopo; sotto c'è l'elenco con lo stato di ogni voce e le richieste che aspettano lo strumento. Le scelte
già fatte sono scritte nel prompt delle conversazioni avviate dopo, così il modello non le richiede.

**Lo studio (costruito il 20 dicembre 2026).** «Svilupparlo» avvia lo studio sul server e la conversazione va
avanti (`tadamoo/selfstudy.py`, `serve/self_study.py`).

- **L'autore** (funzione `self_author`) legge i sorgenti con quattro strumenti di sola lettura (elenca una
  cartella, leggi un file, cerca, proponi) e ha un numero dichiarato di letture; finite quelle deve proporre.
  Consegna analisi, piano, modifiche (testo esatto da trovare e da sostituire, o file nuovi interi), prove,
  rischi.
- **Un programma** trasforma le modifiche in diff, controlla che si applichino ai file come sono e che il
  Python compili, dice se toccano solo foglie o il nucleo, ed esegue i test che la proposta porta: i file
  cambiati stanno in una cartella a parte e vengono caricati al posto di quelli veri solo per quella prova.
- **Il giudice** (funzione `self_judge`) legge proposta, diff ed esito dei test e dice approva, correggi o
  rifiuta. Test rossi o un «correggi» tornano all'autore una volta sola. Se la correzione rompe i test che la
  prima versione passava, alla persona arriva la prima versione, con scritto perché.
- **Nessun file di TaDaMoo viene scritto**, in nessun momento. Proposta, diff e file cambiati restano in
  `<dati>\self\proposals\<limite>\`.
- **La persona** legge tutto in Impostazioni > Memorie > Lezioni, nella pagina: analisi, piano, controlli del
  programma, verdetto del giudice, ogni file con il suo diff, e «Accetta» o «Rifiuta». Rifiutare mette il limite
  nell'elenco come «l'altro modo». Accettare annota il sì e non installa niente: l'installazione di una modifica
  accettata è il passo dopo (cartelle di versione e copia di auto-sviluppo, non costruite).
- **La richiesta lasciata ad aspettare** torna quando lo strumento c'è: la prima conversazione che ha quello strumento
  riceve una nota con le tue parole di allora, ti dice che ora lo strumento esiste e ti chiede se farla. La fa solo
  con il tuo sì; poi la richiesta non aspetta più.

**La capacità resa nota (tua indicazione del 20 dicembre 2026).** Una capacità che è nel codice ma che l'harness
non elenca non verrà usata: il modello non sa che esiste. Perciò ogni modifica porta con sé, nel codice, la voce
che la rende nota.

- **La dichiarazione.** Insieme alle modifiche l'autore dichiara la capacità: un nome, che cosa TaDaMoo sa fare
  adesso, quando usarla, e gli strumenti dell'agente che la danno. Senza dichiarazione, o con uno strumento che
  nessun sorgente registra, la proposta torna indietro.
- **Il registro.** È un file dei sorgenti, `tadamoo/selfmade_register.py`: viaggia con il codice e si installa
  dove si installa il codice. La voce la scrive il programma, non l'autore, ed entra nella proposta come una
  modifica in più, che leggi con le altre. Uno strumento reso migliore sostituisce la sua voce.
- **Il giudice** legge anche la voce: deve dire il vero su ciò che il codice fa.
- **Come l'harness lo sa** (`tadamoo/selfmade.py`, letto all'avvio di ogni conversazione): una riga nel blocco
  «cosa sei» nomina le capacità i cui strumenti ci sono in quella conversazione; `self_status` le elenca; un
  limite che una capacità ha tolto non viene più scritto come «non c'è ancora».
- **Al momento giusto.** Ogni capacità è anche una voce dell'indice delle capacità: quando il modello cerca un
  modo per fare una cosa (`find_capability`), trova lo strumento e quando usarlo.
- In Lezioni la proposta mostra «Che cosa TaDaMoo saprà di saper fare».

**Tre studi veri (20 dicembre 2026).** Autore DeepSeek 4.1 Flash, giudice Qwen 3.8 Flash, nessun file dei
sorgenti toccato. Sono tre casi, non una misura.

- *Strumento che manca* (`contacts_add`): 328 secondi, 26 chiamate dell'autore; tre file, 110 righe; i suoi 4
  test passano e 66 test dei dintorni passano con la proposta al posto dei file veri. Il giudice chiede ancora
  correzioni: la proposta aggiunge anche uno strumento di lettura che nessuno aveva chiesto.
- *Strumento migliorabile* (`list_directory` senza la data): 390 secondi, 24 chiamate; la prima versione passa
  i suoi 8 test, la correzione chiesta dal giudice ne rompe uno, e il giudice trova l'errore vero (l'ordine per
  data fatto dopo il taglio a 500 voci). Da qui la regola «arriva la prima versione».
- *Strumento migliorabile* (`self_status` non dice quale modello risponde): 199 secondi, 30 chiamate; tre file,
  44 righe, 9 test passano, 24 dei dintorni passano, il giudice approva al primo giro.

L'autore legge fra 0,5 e 0,85 milioni di token per studio (quasi tutti in cache) e ne scrive fra 17 e 30 mila.

**Prova sull'app (20 dicembre 2026).** Server di prova con la sua cartella dati, quattro conversazioni dalla
Chat, modello glm-5.4 di Z.AI (i due fornitori Qwen hanno rifiutato il modello e la chiamata è passata al
fornitore successivo). Il modello ha chiamato lo strumento in tre conversazioni su quattro, sempre dopo
aver cercato altre strade, e in una solo dopo il richiamo di «Work until done»; nell'altra non l'ha chiamato
perché il prompt diceva già la scelta fatta, ed è il comportamento voluto. Domanda, bottoni, elenco e «Togli dalla lista» hanno funzionato. La seconda domanda
(«intanto?») è nata da questa prova.

**Seconda prova sull'app (20 dicembre 2026, sera).** Stesso tipo di server di prova, modello Qwen 3.8 Flash
(nel registro delle chiamate ha risposto solo lui). Alla richiesta «aggiungi un contatto ai Contatti di TaDaMoo,
non in un file» il modello ha chiamato lo strumento al primo giro; sono comparse la prima domanda e, dopo
«svilupparlo», la seconda («intanto?»); con «no, aspetta lo strumento» il modello ha detto che la richiesta resta
annotata e l'elenco in Lezioni mostra la riga «Aspetta lo strumento» con le parole della persona. Una
conversazione, non una misura.

**Costo.** La domanda non costa: è una chiamata a uno strumento dentro il turno già in corso. Lo studio
dell'autore costa token (i numeri sono qui sopra) e parte solo dopo il sì della persona alla domanda.

## Il percorso di una modifica

Ogni modifica ha un identificativo (`sm-<data>-<numero>`) e uno stato nel registro delle evoluzioni. Nessun
passo si salta; un passo fallito ferma il percorso e lascia scritto perché.

```mermaid
flowchart TD
    A["1. Opportunità o problema (scheda nel registro)"] --> B["2. Indagine: modello di sé, sorgenti, tracce"]
    B --> C["3. Soluzione tecnica e criteri di accettazione decisi prima"]
    C --> D["4. Checkpoint git e ramo nuovo in coda alla catena, nella copia di auto-sviluppo"]
    D --> E["5. Codice e test nuovi, scritti nel clone"]
    E --> F["6. Analisi d'impatto: giudice separato, sul diff"]
    F --> G{"7. Classe di rischio e modo"}
    G -->|"vietato"| X["Fermata: solo proposta, mai eseguita"]
    G -->|"serve il sì"| H["8. Rapporto e richiesta, legata all'hash del diff"]
    G -->|"autonomo per questa classe"| I
    H -->|"approvato"| I["9. Build candidata e test nel clone"]
    H -->|"rifiutato o modifiche chieste"| R["Registro: rifiutata, con il motivo"]
    I -->|"test rossi"| RB["Ritorno: ramo lasciato, registro aggiornato"]
    I -->|"verdi"| J["10. Consegna allo strato di controllo: installa, riavvia, verifica"]
    J -->|"verifica fallita"| RB2["Ritorno automatico alla versione di prima"]
    J -->|"sana"| K["11. Misura dopo, confronto con prima, registro e modello di sé aggiornati"]
```

Il passo 6 è obbligatorio e non è una rilettura di chi ha scritto. Riceve soltanto: il diff, i criteri di
accettazione, il modello di sé. Non riceve la conversazione né il ragionamento dell'autore. Il suo esito è
un oggetto con campi fissi (file toccati, chiamanti, test che li coprono, classe di rischio calcolata in
codice, obiezioni); il modello aggiunge le obiezioni, non decide la classe.

## Quando TaDaMoo propone da sé (tua regola del 20 dicembre 2026)

Proporre da sé sì; studiare e installare solo con il tuo via. Il percorso ha tre domande, tutte a te.

1. **Prima dello studio.** L'harness chiede se vuoi quello strumento o quella capacità, dicendo che può voler dire
   cambiare il proprio codice, e se avviare una sessione di esplorazione e ricerca su come farlo. Costruito per i
   limiti incontrati in conversazione («sviluppalo, o un altro modo?»).
2. **Il risultato**, in dettaglio: analisi, piano, codice da cambiare. Costruito (Lezioni).
3. **Alla fine**, tre risposte: renderlo codice vivo, rielaborarlo e come, lasciar perdere. Costruiti «rielaborala»
   (scrivi che cosa cambiare: lo studio riparte dalla proposta letta e dalle tue parole) e «rifiuta». «Accetta»
   mette la modifica nella catena della copia di auto-sviluppo, con i suoi test eseguiti lì (`git-and-update.md`);
   è in uso quando il programma viene compilato e avviato dalla copia. «Toglila» la riporta indietro.

Quando l'harness fa la prima domanda senza che tu abbia chiesto nulla: non un numero fisso di successi, decide il
modello quando ha senso, in tre casi, tutti costruiti. Per i primi due il modello ha lo strumento
`self_propose_capability` (`tadamoo/selflimits.py`): a richiesta finita, al più una proposta per risposta e solo se
nessun connettore la dà, dice che cosa TaDaMoo saprebbe fare e perché; la domanda arriva in chat con due bottoni
(«Sì, studiala», «Non ora»). Sì: parte lo studio. Non ora: non viene riproposta, e lo studio si può avviare da
Lezioni. Dove nessuno può rispondere la proposta aspetta in Lezioni. Per il terzo: un limite per cui avevi scelto
«l'altro modo» e che torna più di tre volte ti viene richiesto una volta, dicendo quante volte è capitato; poi il
conteggio riparte. Una ricerca fatta da un programma su tutto il codice (strumenti che leggono senza il gemello che
scrive) non è costruita: giudica il modello mentre lavora.

1. **Conseguenza immediata di una capacità che c'è già.** Manca il pezzo ovvio: uno strumento che legge senza
   il gemello che scrive, un parametro che ci si aspetta.
2. **Utile in generale**, non solo per la richiesta di adesso.
3. **Una richiesta simile fatta più di tre volte.** Il conteggio c'è già: le segnalazioni dello stesso limite
   si sommano.

Anche in questi casi lo studio non parte da solo: l'harness te lo propone e aspetta il tuo sì.

## Classi di rischio

Calcolate in codice dai percorsi toccati dal diff; vale la classe più alta.

| Classe | Cosa tocca | Esempi |
|---|---|---|
| 0 | Dati di estensione, non codice del programma | abilità, abilità personali, mod, ricette apprese, lezioni, preset |
| 1 | Foglie: uno strumento nuovo o un connettore, test aggiunti, documenti | `tadamoo/*_tools.py` nuovi, `docs/` |
| 2 | Nucleo e interfaccia | `agent_loop.py`, `session.py`, `stack.py`, `serve/handler.py`, pagine web, app desktop e Android |
| 3 | Strato di controllo, permessi, motore | `permissions.py`, `rule_of_two.py`, `audit.py`, supervisore, il codice dell'auto-evoluzione, `src/`, `include/` |

La classe 0 esiste già oggi con le sue regole (un mod nasce spento, un'abilità si approva). Questa proposta
non la cambia.

## I tre modi

| | Piena autonomia | A richiesta | Autorizzazione richiesta |
|---|---|---|---|
| Chi avvia | TaDaMoo, dal registro | tu, con una frase | TaDaMoo, dal registro |
| Chi dà il via alla scrittura | nessuno, entro la classe consentita | la tua richiesta vale da via per quell'obiettivo | tu, sul rapporto di quella modifica |
| Vantaggi | miglioramento continuo, nessuna attesa | tu scegli l'argomento, nessun lavoro a sorpresa | vedi tutto prima; ogni sì è legato a un diff |
| Svantaggi | errori che si sommano; un'iniezione di istruzioni può diventare codice; difficile capire dopo perché qualcosa è cambiato | l'obiettivo detto a parole può essere inteso largo | richieste che si accumulano; fatica di lettura, con il rischio di approvare senza leggere |
| Rischio operativo | cadute dopo un aggiornamento mentre non ci sei | basso | basso |
| Cosa serve perché regga | strato di controllo imposto dal sistema, ritorno automatico provato, task fissi di confronto | criteri di accettazione mostrati prima di scrivere | rapporto leggibile in pochi minuti |

**Proposta di partenza.** Modo generale «autorizzazione richiesta», con il modo scelto per classe:

| Classe | Proposta | Motivo |
|---|---|---|
| 0 | come oggi | è già deciso |
| 1 | a richiesta; autonoma dopo un numero di modifiche riuscite che scegli tu | effetto circoscritto, ritorno semplice |
| 2 | autorizzazione richiesta | un difetto qui ferma tutte le conversazioni |
| 3 | mai dal modello: solo proposta scritta, la modifica la fai tu o una sessione che avvii tu | è lo strato che rende sicuri gli altri |

Il modo è una tabella `classe -> modo` in un file che lo strato di controllo legge e il modello non scrive.
Si può restringere per componente (un percorso con il suo modo) e per operazione (scrivere, installare,
riavviare sono tre permessi distinti: si può lasciare che scriva e provi in autonomia e chiedere il sì solo
per installare).

**Cosa vuol dire un sì.** Vale per un identificativo e per l'hash del diff. Se il diff cambia dopo il sì, il
sì decade. Non si estende a modifiche successive, nemmeno «simili». Dalla pagina puoi approvare, rifiutare,
chiedere cambi, fare domande, chiedere un'altra analisi o un'alternativa: ogni risposta resta nel registro,
e una nuova versione del diff apre una nuova richiesta collegata alla prima.

## Il rapporto d'impatto

Un file per modifica, `<dati>\self\reports\sm-<id>\report.md`, generato per metà da codice (tabelle, grafi,
diff, esiti dei test) e per metà dal modello (spiegazioni). Le parti sono quelle che hai elencato.

| Parte | Contenuto | Chi la produce |
|---|---|---|
| A. Obiettivo | problema, perché serve, capacità aggiunta, scheda d'origine | modello, con il riscontro citato |
| B. Architettura attuale | come funziona oggi, componenti, limiti | modello di sé più modello |
| C. Modifica | file cambiati, nuovi, tolti; classi e funzioni; interfacce; dipendenze | codice, dal diff |
| D. Impatto diretto e indiretto | vedi sotto | codice, poi modello per il commento |
| E. Rischi | regressioni, compatibilità, sicurezza, tempi, memoria, CPU e GPU, concorrenza, dati, guasti, difficoltà del ritorno | giudice separato |
| F. Prove | test unitari, d'integrazione, di regressione, sul programma avviato; criteri, esiti attesi, condizioni di fallimento | modello; esiti da codice |
| G. Git | commit attuale, ramo, checkpoint, file attesi, procedura di ritorno | codice |
| H. Codice | prima e dopo, funzioni complete, file nuovi, diff unificato | codice, dal ramo |
| I. Raccomandazione | fare o no, benefici, cosa resta incerto | giudice separato |

Ogni rapporto porta i diagrammi Mermaid generati dai dati veri: componenti toccati, grafo d'impatto, percorso
di installazione previsto per quella classe.

### Come si calcola l'impatto (parte D)

1. **Insieme di partenza**: funzioni e classi toccate dal diff (`ast` sul prima e sul dopo).
2. **Chi chiama**: chiusura all'indietro sul grafo delle chiamate, a profondità crescente finché si arriva a
   un punto d'ingresso (uno strumento, una rotta, una routine, un comando).
3. **Chi è chiamato**: un passo in avanti, per vedere quali contratti si usano.
4. **Interfacce condivise**: firma cambiata, campo di un file JSON, nome di uno strumento, rotta, testo di un
   messaggio che un altro programma legge (le righe di log che il server interpreta).
5. **Superfici**: per ogni punto d'ingresso raggiunto, la superficie a cui appartiene: MCP, abilità,
   orchestrazione, memoria, piani, processi in background, configurazione, dati salvati, pagine, voce.
6. **Test**: quali test importano i moduli toccati; un modulo toccato senza test è un riscontro di rischio.
7. **Dati salvati**: se cambia la forma di un file della cartella dati, serve una migrazione e la copia prima.
8. **Quello che il grafo non vede** è scritto nel rapporto come elenco («chiamate non risolte in questi
   file»), così sai dove la tabella è incompleta.

```mermaid
flowchart LR
    DIFF["Diff del ramo della modifica"] --> SET["Funzioni e classi toccate"]
    SET --> UP["Chiamanti, fino ai punti d'ingresso"]
    SET --> DOWN["Chiamati, un passo"]
    SET --> IF["Interfacce: firme, file dati, rotte, nomi, righe di log"]
    UP --> SURF["Superfici: strumenti, rotte, routine, pagine, voce"]
    SET --> TST["Test che coprono i moduli toccati"]
    IF --> MIG["Migrazione dei dati salvati"]
    SURF --> CLS["Classe di rischio (dai percorsi, in codice)"]
    TST --> CLS
    MIG --> CLS
    CLS --> REP["Rapporto: tabelle, grafo, elenco di ciò che il grafo non vede"]
```

## Regole del percorso già scritte nel progetto

Vengono da `AGENTS.md` e valgono anche per una modifica fatta da TaDaMoo: commit piccoli con messaggio
`area: cosa fa`, mai amend né push forzato, nessun push senza il tuo sì, i test non si tolgono per far passare
una modifica, i programmi in `bin/` cambiano solo con tutti i test CPU verdi, una modifica numerica al motore
chiede PPL e KLD, il codice del motore non nomina sistemi operativi fuori da `src/platform/`. Il percorso le
controlla con gli script che il progetto ha già (`tools/check_platform_boundary.sh`,
`tools/check_stderr_logging.sh`, `tools/check_file_lines.py`).
