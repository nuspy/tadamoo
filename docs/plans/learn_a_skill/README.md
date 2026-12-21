# Learn a Skill: piano di realizzazione

Piano del 21 dicembre 2026. Non è costruito niente. Scritto da una sessione di progetto per essere realizzato dalla sessione TaDaMoo, fase per fase.

## Che cosa deve fare

Un interruttore, «Impara una skill», che diventa «Ferma la skill». Da quando è acceso, TaDaMoo osserva il lavoro dell'utente sul PC: quali applicazioni si aprono, quali finestre vanno in primo piano, che cosa si clicca e dove, che cosa si scrive e in quale campo. L'utente intanto spiega a voce, o un poco prima o un poco dopo, e può dire che cosa varia da una volta all'altra. A registrazione chiusa, TaDaMoo e l'utente ricostruiscono insieme il flusso di lavoro: il modello propone, l'utente conferma, corregge, spiega. Il risultato è una skill personale che rifà il lavoro, con le sue variabili.

Esempio guida, che il piano deve reggere: un foglio di carta con un elenco di articoli. L'utente apre un programma, fa il login, apre un modulo, scrive un articolo, preme Aggiungi, e ripete per ogni riga. Il numero di righe cambia. La skill deve capire che l'elenco è un ingresso (la foto o la scansione del foglio), leggerlo, ripetere il ciclo per ogni articolo, e alla fine controllare che il numero degli inseriti sia quello dei letti.

## Decisioni dell'utente (già prese, da rispettare)

1. **Dove si accende:** insieme ai Connettori. Imparare una skill è una skill, e le skill si fanno nei Connettori: il pulsante «Impara una skill», che diventa «Ferma la skill», sta nella scheda Connettori, accanto alle skill personali (`serve/web/connectors.js`, `serve/web/pskills.js`); la revisione si apre nello stesso posto. Poiché durante la registrazione l'utente lavora in altre finestre, lo stato e lo stop sono raggiungibili anche dall'indicatore rosso sempre visibile (che ha il suo pulsante «Ferma»), dall'icona nella barra e da una scorciatoia da tastiera. Windows per primo; Mac e Linux dopo.
2. **Browser e applicazioni:** quando va in primo piano un browser, la registrazione passa da Agent Desktop (albero di accessibilità) ad Agent Browser (pagina), e torna a Agent Desktop quando si esce dal browser. Lo stesso scambio vale nell'esecuzione. Così sono coperte le applicazioni normali e le pagine web.
3. **Non si fa ora:** applicazioni senza accessibilità (disegnate a mano), desktop remoto, giochi. Se la finestra in primo piano è di quel tipo, la registrazione lo dice una volta e non finge di vedere.
4. **Applicazioni dell'amministratore:** se la finestra in primo piano appartiene a un processo eseguito come amministratore, il registratore chiede il consenso di Windows (UAC) e riparte elevato. Senza consenso lo dice e continua dove vede.
5. **Privacy:** nessun vincolo. Tutto resta sul PC dell'utente. Le informazioni sono sue, password comprese: le salva solo se lo indica lui, e decide lui come, da adulto. Il rischio si dice una volta, non si nega e non si ripete.
6. **Password: nel vault, e la skill ha accesso al vault.** Le password si salvano nel vault (`tadamoo/vault.py`), non nel testo della skill. La skill le legge dal vault al momento di usarle, con una funzione dedicata del suo ambiente (per esempio `secret("nome")`) che passa dal cancello e dal registro come ogni altra chiamata. Il registratore non scrive nel registro grezzo i tasti digitati in un campo riconosciuto come password: scrive «qui è stata digitata una password nel campo X dell'app Y»; alla revisione l'utente dà il nome della voce del vault e il valore passa direttamente dal campo al vault, senza passare dal modello. Se l'utente preferisce non salvarla, l'ingresso è di tipo `chiedi` (la skill la chiede a ogni esecuzione). Nel prompt il modello vede un segnaposto `<segreto:nome>`, mai il valore.
7. **Antivirus:** alcuni programmi segnalano i ganci sulla tastiera. Un avviso, alla prima accensione e quando il gancio non parte, dice di aggiungere un'eccezione per il programma di registrazione o, se serve, di spegnere l'antivirus per il tempo della registrazione. Il testo dice quale file.
8. **Sicurezza dopo:** finita la realizzazione, una serie di prove assistite. In queste **TaDaMoo non preme mai** i pulsanti che confermano o inviano (Accetta, Salva, Invia, Conferma, Aggiungi, OK di conferma, e simili) perché nello stesso lavoro possono comparire più volte: li lascia premere all'utente, con un avviso breve e non bloccante («premi se va bene»), e aspetta che li prema. Tutto il resto lo fa lui. L'utente può poi dire, per una skill o per un passo, «questo clic fallo tu».
9. **Collaborazione:** l'utente può dire quali sono le parti che variano, con che criterio riempire ogni campo, dove comincia e finisce un ciclo; deve essere facile e naturale. Vedi «Collaborare» sotto.

## Che cosa c'è già (da riusare, non rifare)

- `third_party/agent-desktop` e `tadamoo/computer/` (`backend.py`, `windows.py`, `uia_tree.ps1`, `session.py`, `tools.py`): legge l'albero di accessibilità e agisce per riferimento (clic, scrittura, tasti, finestre, appunti). **Non registra ciò che fa l'utente**: osserva a richiesta.
- `tadamoo/desktop/` (`helper.py`, `bridge.py`, `tools.py`): l'aiutante che gira nella sessione dell'utente e fa ciò che solo quella sessione può fare.
- `tadamoo/browser.py`, `browser_ab.py`, `browser_consent.py` e `third_party/agent-browser`: il browser governato, con la sua lettura della pagina.
- `tadamoo/personal_skills/` (`distill.py`, `authoring.py`, `from_plan.py`, `runner.py`, `store.py`, `values.py`): skill personali come script Python che chiamano gli strumenti con `tool(...)`, con parametri, `ai()` e `ask()`; ogni chiamata passa dai permessi, dagli hook e dal registro. `distill.py` trasforma già conversazioni e piani in skill: Learn a Skill ne è il fratello che parte dalle azioni dell'utente.
- `tadamoo/vault.py`: i segreti.
- `tadamoo/questions.py` e le domande nella chat con pulsanti piccoli: il dialogo di conferma.
- La dettatura: `voice/callbridge/dictation.py` (`DictationManager`), l'STT condiviso (Cohere Transcribe 2 o Whisper). Le frasi hanno un'ora di inizio e di fine.
- `tools/windows/tray/` (icona, scorciatoie) e le pagine in `serve/web/` per il pulsante e la revisione.
- Lettura di immagini (modello con visione o OCR) per la foto del foglio.

## Architettura

```
 registratore ──► cronologia (eventi con ora) ──┐
 dettatura   ──► frasi (con ora) ───────────────┼─► ricostruzione ─► revisione con l'utente ─► skill ─► esecuzione
 (Agent Desktop / Agent Browser: nomi degli elementi)┘     (modello)     (pagina + domande in chat)        (prova assistita)
```

### A. Il registratore

Un processo di sviluppo Windows (C# o Python con le API di Windows; scegliere ciò che regge meglio, e dire perché) che gira nella sessione dell'utente, avviato dall'icona o dalla pagina. Fa tre cose in parallelo:

- **Eventi di Windows:** finestra in primo piano (`SetWinEventHook`), apertura e chiusura di applicazioni, cambio di focus, valore cambiato di un campo, elemento invocato (UI Automation).
- **Mouse e tastiera:** ganci di basso livello. Per ogni clic: posizione, tasto, e l'elemento sotto il mouse con nome, ruolo, identificatore di automazione, catena dei genitori. I tasti digitati si raggruppano **per campo**: un evento «testo» con campo, applicazione e valore, non un tasto per riga. I tasti speciali (Invio, Tab, scorciatoie) sono eventi a parte. Per un campo password: evento «segreto» senza valore, e il valore va al vault (decisione 6).
- **Browser:** se la finestra in primo piano è un browser, gli eventi di pagina vengono da Agent Browser (selettore, ruolo, testo visibile, indirizzo, campo), non dall'albero di Windows. Il cambio avviene da solo, per finestra e per scheda.

Elevazione (decisione 4): se il processo della finestra in primo piano è elevato e il registratore no, chiede UAC e si riavvia elevato; il collegamento con il resto resta lo stesso. Il supervisore ha già un aiutante elevato (`tools/windows/supervisor/Elevated.cs`): valutare se serve o se basta il consenso di Windows sul registratore stesso.

Interfaccia: indicatore rosso sempre visibile durante la registrazione, tasto per sospendere e riprendere (le pause non finiscono nella cronologia), tasto «segna come variabile il valore appena scritto» (e permette di dargli un nome a voce), tasto per fermare. L'interruttore dell'icona e della pagina mostra lo stato; lo stesso comando si può dare a voce («ferma la skill»).

### B. La cronologia (formato)

Un file JSON per riga, in una cartella della registrazione nei dati di TaDaMoo, con l'ora in secondi dall'inizio:

| kind | contenuto |
|---|---|
| `window` | applicazione, titolo, processo, elevato sì/no, desktop o browser |
| `click` | elemento (applicazione, finestra, ruolo, nome, id, percorso) o, nel browser, selettore, ruolo, testo, indirizzo |
| `text` | campo (come sopra), valore, o `secret: true` senza valore |
| `key` | tasto o scorciatoia speciale |
| `focus`, `value`, `wait` | cambi di focus, valori cambiati da soli, attese notevoli (la pagina che carica) |
| `narration` | frase detta, inizio e fine, e le parole chiave riconosciute |
| `mark` | segno dell'utente: variabile, inizio e fine di ciclo, attendi |

Per ogni evento visibile, un riferimento al fotogramma (immagine piccola dell'elemento o della finestra) salvato accanto, per la revisione e per ritrovare l'elemento se cambia nome. I fotogrammi si possono cancellare a fine ricostruzione, su scelta dell'utente.

### C. La voce

La dettatura gira mentre si registra, anche prima e dopo il gesto. Parole chiave riconosciute dal testo, nella lingua dell'utente (almeno italiano e inglese): «questo cambia», «è una variabile», «comincia un ciclo», «fine del ciclo», «aspetta che», «se è vuoto», «di solito», e il nome dato a un valore. Le altre frasi sono spiegazioni libere: restano legate al passo più vicino nel tempo (finestra di qualche secondo, scelta dall'implementatore e provata) e le legge il modello.

### D. La ricostruzione

1. **Compattare**: dagli eventi grezzi ai passi («Apre il programma X», «Accede con utente e password», «Apre il modulo Y»). Gli eventi ripetuti, i movimenti inutili e le attese vengono ridotti, non persi.
2. **Trovare ciò che varia**, per quanto possibile senza modello (come fa `distill.py`): valori digitati diversi nella stessa posizione di una sequenza ripetuta, date del giorno, numeri progressivi, valori segnati dall'utente. Il modello nomina e spiega.
3. **Trovare i cicli**: la stessa sequenza di tre o più passi ripetuta con valori diversi, o un ciclo segnato a voce.
4. **Fonti dei valori**: per ogni variabile, una fonte, scelta con l'utente: `chiedi` (a ogni esecuzione), `foto` (letta da una foto o scansione: righe, articoli), `file` (una colonna di un Excel o CSV), `appunti`, `regola` (spiegata a parole: «le prime sei lettere dell'articolo», «se la quantità è vuota, 1»), `schermo` (un valore che il programma mostra dopo un passo, per esempio un numero generato), `fisso`, `segreto`. Le regole dette a parole diventano codice o istruzioni; se sono ambigue il modello le prova su esempi della registrazione e chiede conferma.
5. **Ingressi**: l'elenco degli ingressi della skill con il loro tipo (la foto del foglio, per esempio) e un controllo di coerenza dichiarato (il numero degli articoli inseriti deve essere quello dei letti).
6. **Riconoscere la skill**: domandare all'utente come si richiama («quando ho un foglio di consegna da caricare») e metterlo nella descrizione.

### E. La revisione (la parte collaborativa)

Una pagina, e le stesse domande disponibili in chat. I passi in italiano semplice, con i punti variabili evidenziati e con esempi presi dalla registrazione («hai scritto ABC123 nel campo Codice: lo tratto come variabile “codice articolo”, va bene?»). Per ogni variabile: il nome, la fonte, la regola, un esempio vero. L'utente corregge, rinomina, toglie e aggiunge passi, spiega a parole o a voce; il modello trasforma le spiegazioni e fa vedere come le ha capite. Per ogni password: il nome della voce del vault dove va (o «chiedila ogni volta»), come dice la decisione 6. Prima di chiudere, un riassunto: nome, a che serve, ingressi, passi, controlli, e il numero di punti che restano al modello. La skill finale è leggibile come testo e modificabile.

### F. La skill e la sua esecuzione

Una skill personale (formato esistente) con in più: ingressi tipizzati e dichiarati con la loro fonte, cicli, e per ogni passo che tocca l'interfaccia: l'azione (clic, scrittura, tasto), l'elemento descritto per nome, ruolo e posizione nell'albero (non per coordinate), e ciò che ci si aspetta dopo (la finestra o il campo che deve comparire). Si esegue con Agent Desktop e Agent Browser, con lo scambio automatico. Dopo ogni passo verifica l'atteso; se non c'è, si ferma e chiede, non indovina. Un elemento che non si trova per nome si cerca per ruolo e posizione; se resta ambiguo, chiede. Il login a due fattori e i codici di verifica non si imparano: la skill si ferma e li chiede.

**Prova assistita** (decisione 8): le prime esecuzioni di ogni skill sono assistite. Ad ogni valore variabile la skill mostra che cosa sta per inserire e aspetta un sì; le correzioni dell'utente diventano regole della skill. I pulsanti che confermano o inviano (elenco per nome in italiano e inglese, più il giudizio del modello sul passo registrato, segnato come `conferma: true` nella skill) non vengono premuti da TaDaMoo: li prema l'utente, con un avviso breve e non bloccante. Quando le correzioni finiscono, l'utente decide se lasciare la skill andare da sola e quali di quei pulsanti può premere TaDaMoo.

## Fasi (ognuna chiusa con prove sull'applicazione vera)

Le prove seguono la regola dell'utente: sul programma realmente avviato, dai comandi veri della GUI, con uno script unico; dove il risultato lo giudica una persona, lo script prepara una pagina di revisione e la apre.

1. **Registratore e interruttore.** Gli eventi di Windows, mouse e tastiera, le tre posizioni dell'interruttore, l'indicatore rosso, la sospensione, l'avviso dell'antivirus, il consenso UAC. Prove con Blocco note, Calcolatrice e un programma con un modulo; cronologia verificata dallo script contro azioni fatte dallo script stesso (clic e tasti inviati da un programma di prova).
2. **Browser.** Lo scambio automatico desktop e browser, per finestra e per scheda; prove con una pagina con modulo in Chrome.
3. **Voce.** Parole chiave e aggancio delle frasi ai passi; prova con frasi registrate a tempi noti.
4. **Ricostruzione e revisione.** Compattare, variabili, cicli, fonti, regole dette a parole, la pagina di revisione e le domande in chat; password nel vault con la skill che le legge da lì. Prova sull'esempio guida con una finta applicazione a modulo.
5. **Esecuzione e prova assistita.** La skill eseguita con controlli, errori che fermano, ingresso da foto, controllo dei conteggi, pulsanti di conferma lasciati all'utente, apprendimento dalle correzioni.
6. **Il programma vero dell'utente.** Una registrazione e una ripetizione del suo lavoro con il foglio, con lui davanti.

## Rischi da tenere d'occhio

- Elementi che cambiano nome o identificatore da una volta all'altra: descrivere per più tratti (nome, ruolo, posizione) e chiedere quando è ambiguo.
- Attese e tempi: ogni passo aspetta l'atteso, non un tempo fisso.
- Accessibilità incompleta di alcune applicazioni: dirlo chiaramente, non fingere.
- I ganci sulla tastiera possono fallire o essere fermati dall'antivirus: l'avviso della decisione 7.
- La registrazione può contenere dati di altre persone sullo schermo: è un fatto da dire una volta, la scelta è dell'utente.
- Le skill che toccano programmi con effetti fuori (invio di moduli, pagamenti) passano dai livelli di permesso come ogni altra azione.

## Come lavorare (regole del progetto)

Commit piccoli con percorsi espliciti, un commit per passo logico, niente worktree, niente copie del repository, niente push (si spinge solo con una full release). Documenti sotto le 300 righe, brevi e senza date né storia. Ogni funzione con interfaccia ha la sua prova sulla GUI vera e la sua parte nel diario `docs/task_diary.md`. Niente installazioni da console per l'utente. Le cose da decidere che non sono nel piano si chiedono all'utente in chat, una alla volta. Per mettere in uso un lavoro si fa una local release (`docs/local-release.md`).
