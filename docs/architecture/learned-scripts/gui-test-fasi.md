# Capacità apprese: GUI, test automatici, fasi

Parte del piano in [index.md](index.md).

## Impostazioni

Una sezione nuova, «Capacità apprese», in Impostazioni > Memorie, sotto «Lezioni dalle attività precedenti»
(`ls-section` in `serve/web/index.html`): è la stessa famiglia di cose, ciò che l'harness ha imparato dal
lavoro passato. File `serve/web/learned.js` e `learned.css`, testi in `i18n.js` con chiavi `lrn.*`, API in
`serve/learned_api.py` sul modello di `serve/lessons_api.py` (raggiungibile solo dalla pagina del server,
azioni con nome, errori in parole per la persona).

In testa alla sezione:

- **Interruttore generale** «Impara dalle attività riuscite». Spento: nessuna traccia catturata, nessuna
  ricerca, `run_learned` non registrato, nessuna chiamata al modello per generalizzare o correggere, nessun
  test eseguito. La libreria resta com'è e si può ancora guardare, modificare e cancellare. Il valore sta in
  `<dati utente>/learned/settings.json`, riletto quando cambia, così arriva a ogni processo senza riavvio
  (come `side_uses.json`).
- **Opzioni**, chiuse finché non si aprono: tracce necessarie (da 2 a 5); esecuzione diretta
  (acceso o spento: spento lascia solo l'offerta al modello); conferma alla prima esecuzione diretta di una
  versione; fallimenti prima della sospensione; soglie della convenienza; comportamento nelle sessioni non
  presidiate; «Cancella tutte le tracce» e «Cancella tutto».

L'uso della sessione tecnica (`learned` in `side_uses`) compare con gli altri usi, dove sono già.

## Elenco

Una scheda per capacità, non una tabella: su uno schermo stretto una tabella scorrerebbe in orizzontale.
Filtro per stato e campo di ricerca. Le bozze sono nell'elenco come le altre, con «in osservazione: 2
tracce su 3».

In fondo, la parte «Non apprese»: le richieste che la scheda di convenienza ha escluso, con le misure, il
motivo e «Impara lo stesso» ([convenienza.md](convenienza.md)).

Sulla scheda chiusa: titolo, stato (parola e icona, non solo colore), ambito (ovunque o il progetto), usi,
riusciti, falliti, giudizi della persona, ultimo uso con il suo esito. Un blocco dice «usato da».

Aperta, sei parti:

| Parte | Cosa mostra | Azioni |
|---|---|---|
| Script | i passi in forma leggibile, i parametri con tipo ed esempio, i modelli di frase che la fanno partire | Modifica |
| Origine | per ogni traccia: data, conversazione (collegamento), richiesta, prova del successo; se la versione viene da una correzione, cosa è cambiato e perché | Cancella una traccia |
| Esecuzioni | `runs.jsonl`: data, come è partita, parametri, esito, e per i fallimenti passo ed errore esatto; bocciature del modello e giudizi della persona con il motivo | |
| Convenienza | le misure, il verdetto e il motivo; il risparmio vero sugli ultimi usi | Cambia verdetto |
| Test | i casi con l'ultimo esito e la data | Esegui i test |
| Versioni | elenco delle versioni con le differenze | Torna a questa versione |

Azioni sulla capacità: Sospendi o Riattiva, Cambia ambito, Esporta come abilità personale, Elimina.

- **Modifica.** Titolo, descrizione, parametri e modelli di frase in un modulo; i passi in righe (strumento,
  argomenti, cattura, condizione), con il JSON intero per chi lo preferisce. Al salvataggio il codice valida
  (strumenti esistenti, argomenti validi, testi che passano `inject_screen`), crea una versione nuova,
  aggiorna i test e li esegue. Un errore è detto riga per riga e niente viene salvato a metà.
- **Elimina.** Chiede conferma, poi cancella la cartella: ricetta, versioni, tracce, test, esecuzioni. La
  voce esce dall'indice delle capacità. Una richiesta uguale, in futuro, ricomincia da zero tracce.

La pagina segue le regole di interfaccia del progetto: pensata da 360 px in su, bersagli di almeno 48 px,
tutto raggiungibile da tastiera e senza passaggio del mouse, anello del fuoco visibile, contrasto 4,5:1,
`prefers-reduced-motion` rispettato, margini sicuri. Va costruita con le skill di design previste
(`frontend-design`, `ui-ux-pro-max`, `impeccable` per la revisione).

## Test automatici

Due livelli. Nessun elenco di prove da fare a mano, in nessuno dei due.

### Test del meccanismo (nel repository)

Test di codice, senza modello e senza GPU, sul modello di `tests/test_lessons.py`:

- libreria: scritture concorrenti, versioni, cancellazione completa;
- prove del successo: ogni riga della tabella, con risultati veri registrati e con risultati quasi giusti che
  devono essere rifiutati;
- registratore: tracce intere, segreti mascherati, tracce scartate (fallite, corrette, solo letture, origine
  esterna);
- potatura, allineamento, parametri: su tracce di esempio, comprese quelle con tentativi falliti in mezzo;
- generalizzazione e correzione con un modello finto: risposte valide, e risposte da rifiutare (strumento
  mai visto, passo inventato, argomenti che non riproducono le tracce, testo che legge come un ordine);
- ricerca: frasi che devono partire, e un corpus di frasi che **non** devono (negazioni, una parola in più,
  due numeri, due capacità candidate, frase di un'altra capacità);
- interprete: il test di equivalenza dei permessi ([fiducia-ed-errori.md](fiducia-ed-errori.md));
- fallimenti: nessuna riesecuzione, nota al modello con i passi già fatti, sospensione alla soglia;
- convenienza: tracce di esempio per ogni verdetto e per ogni domanda dell'ordine; il campo del modello
  abbassa e non alza; la scelta della persona prevale;
- turno di chiusura e giudizi: nessuna risposta scritta dall'harness; bocciatura esplicita e implicita;
  il silenzio non conferma; Giusto annulla una bocciatura; ogni tipo di Sbagliato porta alla sua correzione;
- blocchi: nascita da tracce di firme diverse, espansione, versione fissata, adozione solo con i test
  verdi, eliminazione di un blocco in uso; il test di equivalenza dei permessi su una ricetta composta;
- firme: ogni tipo di cambiamento e lo stato che ne segue;
- interruttore spento: nessun file scritto, nessuno strumento registrato, nessuna chiamata;
- API e pagina: `serve/tests/test_learned_api.py`, `test_learned_page.py`.

Con il modello vero: un caso in `tadamoo/eval/cases/`, sul modello di `e10_lessons.py`, che misura se una
capacità nata da tre esecuzioni copre correttamente la quarta e non copre le richieste vicine. È uno script
che gira e giudica da solo; aspetta la GPU libera e il via del proprietario.

### Test di ogni capacità (generati)

I test di una capacità sono **dati**, non codice generato: `tests.json` nella sua cartella, eseguiti da un
unico esecutore (`selftest.py`). Nessun test compie l'azione vera: gli strumenti sono sostituiti da uno
strato finto che risponde con i risultati registrati nelle tracce.

| Tipo di caso | Da dove nasce | Cosa verifica |
|---|---|---|
| `replay` | uno per traccia | con i parametri della traccia la ricetta fa le stesse chiamate con gli stessi argomenti, e con i risultati registrati arriva alla prova del successo |
| `match` positivo | uno per richiesta d'esempio | la ricerca riconosce la richiesta ed estrae i parametri della traccia |
| `match` negativo | generato: la richiesta negata, con una clausola in più, con due valori; le richieste d'esempio delle altre capacità | la ricerca non dà l'esecuzione diretta |
| `schema` | uno per passo | gli argomenti sono validi per lo schema di oggi dello strumento |
| `gate` | uno per strumento usato | con una regola `deny` su quello strumento la ricetta si ferma lì con un rifiuto; con un gestore che chiede, la domanda è quella dello strumento |

### Ciclo di vita

| Evento | Cosa succede ai test |
|---|---|
| nasce la capacità | i casi sono generati nello stesso passo della ricetta; devono passare perché diventi `active` |
| arriva una traccia nuova (uso riuscito, frase nuova) | si aggiungono i suoi casi `replay` e `match` |
| il modello corregge la ricetta | i casi sono rigenerati per la versione nuova dall'insieme delle tracce valide, compresa quella arrivata dopo i fallimenti; devono passare perché la correzione sia accettata |
| la persona o il modello modificano la ricetta | i casi sono ricalcolati ed eseguiti al salvataggio. Un caso `replay` in cui la ricetta modificata fa una chiamata che nessuna traccia contiene non ha un risultato registrato da usare: è marcato «da confermare», la capacità va `trial`, e la prima esecuzione vera riuscita registra il risultato che mancava |
| cambia la firma di uno strumento | i test sono rieseguiti; l'esito decide lo stato |
| la persona preme «Esegui i test» | rieseguiti, esito nell'elenco |
| la capacità è eliminata | `tests.json` e `selftest.json` spariscono con la cartella |

Non c'è un giro periodico: i test girano agli eventi sopra.

### Prova sull'applicazione vera

Uno script unico (`tests/live/learned_gui.py`) avvia l'applicazione con una cartella dati sua
(`TADAMOO_DATA`), e agisce sui comandi veri della GUI, in sequenza e senza riavvii. Cresce con le fasi: ogni
fase aggiunge i passi di ciò che ha costruito. Completo:

1. accende l'interruttore; fa tre volte una richiesta innocua a un servizio di prova locale (un server MCP
   che restituisce un identificativo e uno stato), con valori diversi;
2. verifica nell'elenco: bozza con 1, 2 tracce, poi attiva; test superati;
3. quarta richiesta: verifica dal registro di audit che le chiamate fatte sono quelle della ricetta, con i
   valori scritti nella GUI, e che il modello è stato chiamato una volta sola, per il turno di chiusura;
   preme Sbagliato, scrive il motivo, e verifica la riga in `runs.jsonl` e la correzione che ne segue;
   fa due volte una richiesta da una sola chiamata e verifica che finisca tra le «Non apprese»;
4. fa fallire il servizio due volte: verifica la nota al modello, la sospensione, la correzione, i test
   rigenerati;
5. modifica un passo dalla GUI, verifica versione e test; spegne l'interruttore e verifica che la richiesta
   vada al modello; elimina e verifica che la cartella non ci sia più.

Per ogni azione lo script confronta la funzione chiamata nel server e i suoi parametri con ciò che è stato
impostato nella GUI. Alla fine prepara e apre una pagina HTML di revisione per ciò che va giudicato a
occhio (l'elenco a 360, 390 e 1280 px). Usa il modello vero: aspetta il via del proprietario. Non fa mai
telefonate.

## Consegna a fasi

Ogni fase si chiude con i suoi test verdi e, dalla fase 2, con il giro dello script sull'applicazione vera.
Fino alla fase 3 compresa niente di appreso viene eseguito.

| Fase | Contenuto | A cosa serve |
|---|---|---|
| 0 | libreria, modello dei dati, tabella delle prove del successo, registratore di tracce, scheda di convenienza calcolata ma non usata, conteggio dei pezzi che ricorrono tra compiti diversi, test di equivalenza dei permessi scritto contro `call_tool` | vedere su conversazioni vere se le tracce e le prove sono giuste, e avere i numeri per le soglie, senza effetti |
| 1 | verdetto di convenienza, raggruppamento, potatura, parametri, chiamata al modello, verifica, test generati: nascono bozze e capacità «attive» che nessuno usa ancora | giudicare la qualità delle ricette prima di eseguirne una |
| 2 | Impostazioni: interruttore, elenco, dettaglio, «Non apprese», elimina, sospendi | la persona vede e cancella ciò che è stato imparato prima che qualcosa giri |
| 3 | firme degli strumenti e stato `stale`; modifica a mano con aggiornamento dei test; versioni | |
| 4 | interprete e `run_learned`: offerta al modello, esecuzioni, nota di fallimento, `learned_report`, pulsanti Giusto e Sbagliato | prima esecuzione di ricette, decisa ogni volta dal modello |
| 5 | sospensione per errori, correzione (anche dal giudizio della persona), stato `trial`, conferma per confronto | |
| 6 | esecuzione diretta con il turno di chiusura, con il suo interruttore; comportamento non presidiato scelto dal proprietario | |
| 7 | esportazione come abilità personale; ambito per progetto | |
| 8 | blocchi, se i numeri della fase 0 li giustificano | |

La GUI è alla fase 2 e non alla fine: una funzione che impara da sola non deve eseguire niente prima che la
persona possa vedere e cancellare ciò che ha imparato.
