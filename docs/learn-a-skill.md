# Impara una skill

Mostri a TaDaMoo un lavoro che fai al computer, lo spieghi a voce, e ne esce una skill personale che lo rifà con altri valori. Il piano e le decisioni sono in `docs/plans/learn_a_skill/README.md`.

## Come si usa

1. **Registrare.** In *Connettori > Impara una skill* scrivi un nome (facoltativo), lascia o togli «Registra anche la mia voce» e premi «Impara una skill». Un indicatore rosso resta sopra le altre finestre, con Pausa, Variabile e Ferma. Lavora come sempre.
   - Tasti: Ctrl+Alt+L ferma, Ctrl+Alt+P mette in pausa e riprende, Ctrl+Alt+V segna come «cambia» il valore appena scritto.
   - A voce: «questo cambia», «comincia un ciclo», «fine del ciclo», «aspetta che…», «se è vuoto», «questa è la password», «lo prendo dalla foto». Le altre frasi restano legate al passo più vicino.
2. **Fermare.** «Ferma la skill». Le frasi dette vengono scritte dal servizio vocale (serve il riconoscimento caricato; se manca, le frasi restano e si riprova).
3. **Rivedere.** Nella lista delle registrazioni, «Rivedi». Si decide il nome e a che serve, da dove viene ogni valore che cambia (chiedimelo ogni volta, foto o scansione, file, appunti, regola a parole, sempre uguale), dove sta ogni password (voce del vault, o chiesta ogni volta; la voce si scrive «nome» oppure «nome.campo», e senza campo è «password»: la skill digita `{{vault:nome.campo}}` e il vault riempie il valore da solo, solo verso i siti che la voce nomina), quali pulsanti di conferma preme la persona. Le stesse domande si fanno in chat: il modello le pone una alla volta (`learn_review`, `learn_answer`, `learn_publish`) e la risposta è sempre della persona.
4. **Creare.** «Crea la skill»: finisce tra le skill personali (*Connettori > Skill*).

## Come si avvia una skill

- Dal pulsante **Skill** della conversazione: si sceglie la skill, si compilano i valori (per esempio la foto del foglio) e si avvia.
- A parole: «usa la skill *Fogli di consegna* con questa foto». Il nome non deve essere preciso: va bene una parte («fogli»), un nome con un errore, o anche solo che cosa fa («quella per caricare il foglio nel magazzino»). Se una sola skill corrisponde chiaramente, parte; se due corrispondono ugualmente o nessuna, non si indovina: il modello (o il terminale) elenca le candidate e chiede quale. Il modello chiama `use_skill`; la skill parte quando la risposta in corso finisce. Un valore che manca lo chiede alla persona.
- Dal terminale o dalla chat: `/skilluse <nome o descrizione> campo=valore` (senza nome elenca le skill; lo stesso riconoscimento tollerante).
- Pianificata, come ogni skill personale.

Le prime esecuzioni sono **assistite** (parametro «Prova assistita», acceso): ogni valore viene mostrato prima di scriverlo e si può correggere; i pulsanti segnati «lo premo io» li preme la persona.

## Che cosa viene registrato

Finestre in primo piano (programma, titolo, se è un amministratore, se è un browser), clic con l'elemento sotto il mouse (ruolo, nome, etichetta, identificatore, catena dei genitori, una piccola immagine), testo scritto raggruppato per campo, tasti speciali, in un browser l'indirizzo della pagina e il ruolo e nome dell'elemento della pagina, la voce a frasi con la loro ora. **Il testo scritto in un campo password non viene mai registrato** (il campo si riconosce anche dallo stile del controllo e perde il nome). La cartella di una registrazione è `learn/<id>/` nei dati di TaDaMoo: `events.jsonl`, `draft.json`, `voice/`, `frames/`.

## Come funziona

- `tadamoo/learn/recorder.py`: il registratore, nella sessione della persona (ganci di tastiera e mouse, finestre, interrogazioni di UI Automation con un PowerShell che resta acceso, microfono). Lo avvia l'helper del desktop (`learn_start`) quando il server gira come servizio. Se la finestra davanti è di un amministratore, il registratore chiede il consenso di Windows e riparte elevato con lo stesso orologio.
- `tadamoo/learn/manager.py`: avvio, comandi, stato, trascrizione della voce, bozza, pubblicazione. Rotte `/api/voice/learn/*`.
- `tadamoo/learn/reconstruct.py`: dagli eventi alla bozza (passi in parole, valori che cambiano, cicli detti o ripetuti, ingressi, controlli).
- `tadamoo/learn/draft.py` e `serve/web/learnreview.js`: modifica, domande, cose ancora da decidere.
- `tadamoo/learn/publish.py`: la skill personale (parametri, script, piano).
- `tadamoo/personal_skills/runtime/tadamoo_learn.py`: il lettore. Strumenti del desktop (`computer_*`) per i programmi, del browser (`browser_*`) per le pagine, con lo scambio automatico. Ritrova gli elementi per nome, etichetta e ruolo, mai per coordinate; dopo ogni passo controlla l'atteso; se non trova un elemento o l'atteso non c'è, si ferma e chiede. Le righe di un ciclo vengono da un elenco scritto, da una foto o un documento (lettore di documenti e modello, una volta) o da un CSV; alla fine confronta righe inserite e righe lette.
- `tadamoo/personal_skills/use_tool.py`: lo strumento `use_skill`.

## Limiti

Solo Windows per ora. Programmi senza accessibilità (disegnati a mano), desktop remoto e giochi non si osservano: il registratore lo dice, non finge. Antivirus che proteggono la tastiera possono impedire i ganci: la pagina dà l'avviso e dice come fare. I codici di verifica e il login a due fattori non si imparano: la skill si ferma e li chiede.

## Prove

`tests/test_learn_*.py` e `tests/test_use_skill_tool.py` (senza desktop). Con `TADAMOO_DESKTOP_TESTS=1` si provano il registratore su un modulo vero e su una pagina in Chrome, e `tests/test_learn_e2e.py`: si compila un modulo, si registra, si decide la bozza, si pubblica e si rifà con altri valori su un modulo nuovo. Le prove con la voce vera e con il consenso di Windows sono in `tests/QUEUE_daytime.md`.
