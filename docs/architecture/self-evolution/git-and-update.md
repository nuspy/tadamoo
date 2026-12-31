# Git, build candidata, sostituzione a programma acceso

## Che cosa è costruito

Costruita la copia e la sua catena (`tadamoo/selfgit.py`); non costruite le cartelle di versione, il puntatore e la
sostituzione da parte del supervisore. Finché non ci sono, il programma parte direttamente dalla cartella della copia:
una modifica della catena entra in uso al riavvio successivo.

- **Dopo il tuo sì la modifica entra in uso da sola** (`serve/self_study.py`, `_release_after`): quando è nella catena e i suoi test
  passano, e nessuna conversazione sta lavorando, parte la release locale (`tadamoo/local_release.py`), che compila ciò che serve,
  prova la versione nuova su un'altra porta e riavvia. Vale anche per «Toglila». La conversazione che aveva incontrato il limite
  riceve l'esito, lo racconta e riprende ciò che era rimasto in attesa.
- **Una versione che non si compila, non supera la prova o non parte** viene tolta dalla copia: prima le sole modifiche di TaDaMoo
  non ancora rilasciate, con un commit di revert; se non basta, i file tornano al commit dell'ultima release. L'esito è in
  `release_result.json` nella cartella `self`.

- **Il programma parte dalla copia** (dal 20 dicembre 2026): `supervisor.json` nei dati dice al supervisore la
  cartella da cui avviare (`"root"`), e la copia ha il suo `build-win`, il suo `bin\` e la sua `.venv`. Il supervisore
  legge quel file solo quando parte il servizio. Per tornare al repository principale: cancellare il file e
  riavviare il servizio `TaDaMooSupervisor` da amministratore.
- **Un commit nuovo entra in uso** così: portarlo nella copia (`sync`, o «Porta il mio master nella copia» in
  Lezioni), poi riavviare il programma. Se il commit tocca il motore C++, prima va ricompilato `build-win` nella copia.
- **Dove sta la copia** lo dice `copy.json` nella cartella `self` dei dati (percorso della copia, percorso del tuo
  repository). Senza quel file niente di questo viene usato.
- **Comandi** (solo git, nessun modello): `python -m tadamoo.selfgit status`, `create`, `sync`.
- **`sync`**: `git fetch` dal tuo repository, unione di prova in memoria, poi un commit di unione sulla punta della
  catena. Se c'è un conflitto il comando non unisce nulla e dice quali file.
- **Conflitti, da Lezioni** («Porta il mio master nella copia», `POST /api/self-limits/copy`): dove git non sa unire,
  il modello autore legge ogni punto con il testo di prima e lo scopo della modifica di TaDaMoo, scrive l'unione e
  dice se è sicuro (`tadamoo/selfmerge.py`). Sicuro di tutti i punti: i test arrivati con la catena girano sui file
  uniti e l'unione viene committata (`Self-Resolved`, `Self-Resolved-By`). Non sicuro (le due parti fanno fare alla
  stessa funzione cose diverse), un file eliminato da una parte, un'unione che non compila: il punto aspetta te, con
  le due versioni e l'unione proposta, e tre bottoni: l'unione, quella di TaDaMoo, la tua. Test rossi sul risultato:
  niente viene unito. La regola «vince master» con il revert automatico non è costruita.
- **«Accetta» in Lezioni**: sincronizza, crea il ramo `self/<numero>-<nome>` dalla punta, applica il diff della
  proposta, esegue i suoi test dentro la copia, fa il commit con le righe `Self-*`. Test rossi o diff che non si
  applica: il ramo viene tolto e la punta resta dov'era. La pagina dice ramo, commit ed esito dei test.
- **«Toglila»**: un commit di revert su un ramo nuovo in punta. La storia non si riscrive.
- **Il tuo repository** viene solo letto. Ha la copia come remoto `autodev`: `git fetch autodev` ti porta i rami.

## Tre cartelle invece di una

Oggi sorgenti, programma in esecuzione e luogo di lavoro sono la stessa cartella. La proposta le separa.

| Cartella | Cos'è | Chi scrive |
|---|---|---|
| Il tuo repository (`E:\Projects\basalt`) | i sorgenti, dove lavori tu e le tue sessioni | tu |
| Copia di auto-sviluppo (`E:\Projects\basalt-autodevelop`) | un clone con il tuo repository come origine; uno solo, fisso (deciso il 19 dicembre: è l'unica eccezione al divieto di copie del repository) | l'auto-programmazione |
| Versioni (`D:\TaDaMoo\releases\<id>` su questo PC) e puntatore `current.json` | ciò che gira: una cartella per build, mai modificata dopo la creazione | solo lo strato di controllo |

Il tuo albero di lavoro non viene mai toccato: nessun cambio di ramo, nessuno stash, nessun reset.

## I rami: una catena

Deciso il 19 dicembre. Ogni modifica nasce su un ramo nuovo (`self/<numero>-<nome>`) che parte dalla punta
dell'ultimo ramo di auto-sviluppo, non da `master`: la catena cresce finché tu non decidi di riportarla in
`master`. Ogni versione installata è la punta di un ramo della catena.

- **I tuoi commit entrano nella catena.** Prima di ogni modifica la copia fa `git fetch origin` e unisce
  `origin/master` nel ramo nuovo (un commit di unione, mai un rebase: la storia non si riscrive). I conflitti
  escono subito e piccoli.
- **Una modifica tornata indietro resta nella storia** come coppia commit e revert: il ramo successivo parte
  da dopo il revert.
- **Prendere una modifica senza le precedenti.** In una catena la quinta modifica sta sopra la terza. Per ogni
  modifica il registro tiene da quali altre dipende (stessi file o simboli toccati): la pagina dice «si può
  prendere da sola» oppure «richiede la 0003». Senza questo dato la catena è tutto o niente.
- **Dopo l'unione in `master`** i rami uniti si cancellano (restano i marcatori `self/ok/...`) e la catena
  riparte da `master`.

## Passaggio verso il tuo repository

Il tuo repository **prende**, la copia non spinge mai: in `E:\Projects\basalt` la copia è un remoto
(`autodev`), `git fetch autodev` porta i rami come `autodev/self/...` senza toccare i tuoi file. Poi scegli tu:
unione dell'ultimo ramo (tutta la catena), di un ramo intermedio (la catena fino a lì), oppure `cherry-pick`
di una modifica che il registro segna come indipendente. La pagina delle evoluzioni mostra per ogni modifica
stato, dipendenze e il comando pronto; l'unione la fai tu, nel tuo albero.

## Installazioni distribuite

Un TaDaMoo installato da setup non ha il tuo repository: ha solo la copia di auto-sviluppo.

- **Dove.** La cartella si chiede alla prima accensione della funzione; nessun percorso scelto in silenzio.
- **Cosa.** Un clone del repository pubblico al marcatore della versione installata. Serve git: il setup lo
  porta (MinGit) o usa quello presente.
- **Limite.** Senza compilatori si modificano solo il codice Python e le pagine; app desktop e motore no.
- **Aggiornamenti ufficiali.** A ogni versione nuova la catena locale unisce il marcatore nuovo. Se l'unione
  ha conflitti, la modifica locale viene messa da parte (il ramo resta, non si installa) e la persona lo sa:
  un aggiornamento ufficiale non resta mai bloccato da una modifica locale.
- **Pull request.** La persona può proporre una modifica al repository pubblico: serve il suo account GitHub,
  è un'azione che parte da lei ogni volta (mai da sola: è una pubblicazione), il diff passa da `secret_scan.py`
  e il rapporto d'impatto va nel testo. L'unione in `master` è solo tua.
- **Ramo delle pull request.** Non `master`: un ramo solo per loro, che parte dal punto da cui è partita la
  loro copia, cioè dal marcatore della versione installata (`community/<versione>`, creato a ogni rilascio
  completo). Da lì scegli tu cosa portare in `master`.
- **Diritti sui contributi.** Passano al proprietario del progetto anche se il codice l'ha scritto
  l'installazione di un altro, perché la modifica si possa distribuire come il resto del codice. Il testo
  che vale è la sezione «Contributions» del `README.md`: cessione di tutti i diritti (dove la legge non la
  ammette, una licenza perpetua con diritto di rilicenziare), licenza di ritorno a chi ha scritto, dichiarazione
  che il contributo è suo da dare e non porta segreti, nessun compenso. Chi propone lo accetta prima che la
  pull request parta: il programma mostra quello stesso testo e chiede il sì nella chat, a ogni invio.

## Prima di ogni modifica

1. Trova il repository e controlla che sia quello atteso (origine e primo commit).
2. Legge il ramo e il commit del tuo repository e lo stato dei file (`git status --porcelain`).
3. Segna i **file tuoi**: quelli modificati o non tracciati nel tuo albero. Se la modifica proposta tocca uno
   di quei file, il percorso si ferma e lo dice: le tue modifiche non sono ancora un commit e non si possono
   né leggere come base né sovrascrivere.
4. Nella copia: `git fetch`, ramo nuovo dalla punta della catena, unione di `origin/master`, marcatore
   `self/base/sm-<id>` sul commit di partenza. Il commit di partenza e l'identificativo della versione in
   esecuzione vanno nel registro.

## Il commit

Uno o più commit piccoli sul ramo, nello stile del progetto, con righe finali lette da codice. Un esempio
(i valori sono inventati):

```
tools: the contacts list can be written by the agent

Self-Mod-Id: sm-20261219-003
Self-Objective: add the missing write tool for contacts
Self-Components: tadamoo/contacts.py, tadamoo/tools/extra.py
Self-Reason: opportunity op-0142 (read-only tool without a writer)
Self-Tests: 46 passed, 0 failed (tests/test_contacts.py, tests/test_tools.py)
Self-Base: 2f82260b7
Self-Mode: authorization (approved by the owner, report sha256 ...)
```

A installazione riuscita il commit riceve un marcatore `self/ok/sm-<id>`; a ritorno indietro
`self/reverted/sm-<id>`.

## Ritorno indietro

Due cose distinte, sempre tutte e due.

- **Programma**: il puntatore torna alla versione di prima, che è ancora sul disco. Non dipende da git.
- **Sorgenti**: `git revert` dei soli commit con quel `Self-Mod-Id`, come commit nuovi sul ramo. Mai `reset`,
  mai `checkout` di file, mai sul tuo albero. Se dopo quella modifica ne sono arrivate altre che la usano, il
  revert può non applicarsi: allora si ferma e chiede, non forza.

```mermaid
flowchart TD
    A["Stato del tuo repository: ramo, commit, file modificati"] --> B{"La modifica tocca file tuoi non committati?"}
    B -->|sì| STOP["Fermata con l'elenco dei file"]
    B -->|no| C["Copia: fetch, ramo nuovo dalla punta della catena, unione di origin/master"]
    C --> D["Commit con le righe Self-*"]
    D --> E{"Build e test della candidata"}
    E -->|rossi| F["Ramo lasciato com'è, registro: fallita"]
    E -->|verdi| G["Installazione dallo strato di controllo"]
    G --> H{"Verifica dopo il riavvio"}
    H -->|sana| I["Marcatore self/ok, ramo offerto al tuo repository"]
    H -->|fallita| J["Puntatore alla versione di prima, riavvio"]
    J --> K["git revert dei commit di sm-id, marcatore self/reverted"]
    K --> L["Registro: ritorno, con la causa"]
```

## Build candidata

Una versione è una cartella completa: codice Python, pagine, `bin/` del motore, app desktop, supervisore
escluso (vedi [security.md](security.md)), più `manifest.json` con commit, data, hash di ogni file e
l'identificativo della versione di partenza. La `.venv` è condivisa quando `uv.lock` non cambia, altrimenti la
versione ha la sua.

Cosa si costruisce dipende da cosa tocca il diff:

| Tocca | Costruzione | Prove prima di installare |
|---|---|---|
| Solo Python o pagine | copia dei file dal commit (`git archive`), nessuna compilazione | test di `tests/` e `serve/tests/`, avvio di un server di prova su un'altra porta con la sua cartella dati (`TADAMOO_DATA`), `/health`, replay delle tracce fisse |
| App desktop, icona | `dotnet publish` in una cartella vuota | i test di `tools/windows/desktop_tests` |
| Motore C++ | fuori dalla prima versione | — |
| App Android | fuori: si installa sul telefono, non qui | — |

Il server di prova è la parte che dice se la versione parte davvero: compilare non basta. Non usa la porta
8080, non usa la cartella dati vera e non carica un modello.

## Da quale copia si costruisce

| Build | Da dove | Cosa contiene |
|---|---|---|
| Locale, di ogni giorno e di sviluppo | la copia di auto-sviluppo, dopo aver unito i commit di `E:\Projects\basalt` | `master` più le modifiche di auto-sviluppo in uso |
| Rilascio completo | solo `E:\Projects\basalt` | `master`: quello che hai unito tu |

Così una modifica di auto-sviluppo resta in uso da un build all'altro e si può giudicare nel tempo, senza
doverla prima portare in `master`. Tre regole la tengono leggibile.

- **Conflitto nell'unione.** Vince `master`. La modifica in conflitto esce dalla catena con un revert e torna
  nel registro come «da rifare sulla base nuova»: un build non resta mai fermo per una modifica locale.
- **Di chi è un difetto.** L'identificativo della versione dice il commit di `master` e l'elenco delle
  modifiche di auto-sviluppo attive. Un build di solo `master` si può sempre fare e attivare: è il confronto
  che dice se un difetto viene da una modifica o dal resto.
- **Prima di un rilascio completo.** La pagina elenca le modifiche in uso che non sono in `master`, con da
  quanto girano e come sono andate. È il momento in cui scegli cosa portare: quello che non porti non è nel
  rilascio, anche se sul tuo PC c'era.

Entrano solo i commit: il lavoro non ancora committato in `E:\Projects\basalt` non è nel build locale.

### Sincronizzazione automatica

Un comando solo (`sync`), di solo codice, chiamato in due momenti: in sottofondo quando `master` cambia (lo
strato di controllo guarda `.git\logs\refs\heads\master` del tuo repository, senza scriverci nulla) e sempre
all'inizio di un build.

1. `git fetch origin` nella copia; se `origin/master` è già nella punta della catena, fine.
2. Unione di prova in memoria (`git merge-tree --write-tree`), senza toccare i file della copia.
3. Pulita: commit di unione sulla punta, con la riga `Self-Sync: <commit di master>`.
4. In conflitto: vince `master`, come sopra; se il revert non si applica si ferma e avvisa.
5. Test sulla punta unita. Rossi: si rifanno su solo `master`. Rossi anche lì, il difetto è in `master` e
   viene segnalato; verdi lì, si cerca la modifica di auto-sviluppo che non regge togliendole una alla volta.
6. Cartella di versione candidata, provata sul server di prova.

Deciso: fin qui è automatico; l'**installazione** parte con il tuo sì alla modifica, perché ogni installazione è un riavvio.
La sincronizzazione aspetta se l'auto-programmazione sta lavorando nella copia, e si ferma se `origin/master`
non discende più dal `master` già unito. La risoluzione dei conflitti da parte del modello non c'è: sarebbe
una modifica fuori dal percorso con rapporto e autorizzazione.

**Niente modo «dai sorgenti».** Deciso: il programma vero gira sempre da una cartella di versione. Lo sviluppo
a mano è quello fatto con le sessioni di Claude in `E:\Projects\basalt`, e arriva al programma vero per la
stessa strada di tutto il resto: commit, sincronizzazione, candidata, installazione. Un lavoro non ancora
committato si prova su un server di prova avviato dai sorgenti, su un'altra porta e con la sua cartella dati.

## Sostituzione a programma acceso

Chi sostituisce è lo strato di controllo, un processo che non fa parte della versione sostituita: il
supervisore esistente (`TaDaMooSupervisor`, servizio Windows; su Linux l'unità systemd) con un comando in più.
Il server chiede; il supervisore esegue.

```mermaid
sequenceDiagram
    participant S as Server in esecuzione
    participant C as Strato di controllo (supervisore)
    participant N as Versione nuova
    S->>C: richiesta di installazione: sm-id, cartella candidata, hash del manifesto, prova del sì
    C->>C: controlla manifesto, modo, sì, classe; scrive install.json (stato: preparata)
    C->>S: avviso di riavvio
    S->>S: non accetta turni nuovi; avvisa le pagine e i canali
    S->>S: lascia finire i turni in corso o li mette in attesa entro il tempo scelto
    S->>S: salva registro dei task, piani, memoria; stato delle conversazioni: dormant
    S->>C: pronto (uscita con il codice di installazione)
    C->>C: install.json: in corso; puntatore current -> versione nuova (rinomina atomica)
    C->>N: avvio
    N->>C: /health e controllo dei componenti critici
    alt sana entro il tempo
        C->>C: install.json: confermata; la versione di prima resta sul disco
        N->>N: riprende i task in attesa dove è sicuro
    else non parte, cade, o un componente critico manca
        C->>C: puntatore -> versione di prima; install.json: tornata indietro
        C->>S: avvio della versione di prima
    end
```

Punti che contano su Windows.

- **File aperti.** Un `.exe` o una `.dll` in uso non si sovrascrive. Per questo nessun file viene sostituito:
  la versione nuova è un'altra cartella e cambia solo il puntatore, un file piccolo scritto con rinomina
  atomica. Il supervisore legge il puntatore a ogni avvio.
- **Chi possiede i processi.** Il motore resta nel job object del server (`serve/util/winjob.py`) e finisce
  con lui. Il servizio vocale e l'helper del desktop sono processi a parte: il manifesto dice se la modifica
  li riguarda; se no, restano accesi (oggi un riavvio del server riavvia anche la voce e scarica XTTS).
- **Installazione interrotta.** `install.json` è il diario: `preparata`, `in corso`, `confermata`,
  `tornata indietro`. All'avvio del supervisore uno stato `in corso` senza conferma vale come fallimento e
  riporta alla versione di prima.
- **Riavvio riuscito a metà.** Il server risponde a `/health` ma un componente è rotto. La verifica legge un
  elenco di controlli con esito (`GET /api/self/health`: registro degli strumenti caricato, sessioni lette,
  pagina servita, un turno a vuoto sul canale tecnico, MCP avviabili) e ha un **periodo di osservazione**:
  cadute ripetute nei primi minuti dopo un aggiornamento fanno tornare indietro, invece delle attese di
  2, 5, 10, 30, 60 secondi di oggi.
- **Dati salvati.** Una versione che cambia la forma di un file della cartella dati porta la sua migrazione e
  la copia del file prima; il ritorno indietro rimette la copia. Una migrazione che non si può annullare alza
  la classe a 3.
- **Compatibilità.** Il manifesto dichiara la versione minima dello strato di controllo che sa installarla.
- **Cosa non riprende.** Un turno interrotto a metà di un'azione con effetto fuori (una telefonata, un invio)
  non si rifà da solo: resta nel registro dei task come interrotto, con quello che era già partito
  (`rewind.py` lo sa già dire).
- **Quando non si installa.** Mentre un modello si carica, durante una sessione vocale o una telefonata,
  mentre un piano o una routine sono in corso senza punto di sosta: l'installazione aspetta.

Le versioni vecchie non si cancellano da sole: l'elenco è nella pagina e cancellarle è una tua scelta. Su
questo PC stanno su D; un'installazione distribuita le tiene nella cartella del programma.
