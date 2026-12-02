# 4. Qualità: provare che i risultati sono almeno buoni quanto prima

## 4.1 Dove Code Mode può migliorare il lavoro, non solo il costo

- **Cicli su molti elementi.** «Controlla questi 30 link», «leggi i 12 file che usano X e dimmi quali chiamano Y». Oggi sono 30 giri, o il modello si ferma prima. Con uno script è un ciclo, e torna l'elenco.
- **Filtrare risultati grandi prima che il modello li veda.** Lo script legge, cerca e taglia, e torna solo le righe utili. È il punto dove contano le dimensioni misurate: `read_file` ha mediana 3.770 caratteri e massimo 40.097.
- **Unire fonti.** Note del progetto, note di altri progetti, memorie sulla persona, conversazioni passate e stato delle sessioni, in un solo passo: «cosa avevamo deciso su X, in quale chat, e c'è un task aperto?».
- **Meno compattazioni.** Il contesto cresce meno, quindi le compattazioni arrivano più tardi, e si perde meno per riassunto.
- **Meno esposizione ai testi di fuori.** Una pagina letta dentro uno script è una variabile Python. Arriva al modello solo la parte che lo script restituisce, recintata come dato. È un effetto secondario e non sostituisce le difese che ci sono.

## 4.2 Dove può peggiorare

- **Un modello più debole scrive script sbagliati.** Firme sbagliate, nomi inventati, eccezioni non gestite, cicli che chiamano la cosa sbagliata 50 volte.
- **Meno lavoro visibile passo per passo.** La persona vede un blocco, non una sequenza. Il rimedio è `02_architettura.md` §2.4.
- **Uso sbagliato.** Uno script per una chiamata sola costa un giro in più per niente: scrittura e lettura del risultato.
- **Perdita di informazione.** Lo script filtra troppo, e il modello non vede il dettaglio che serviva. Il modello deve poter rileggere il risultato completo: è un file se è grande, come oggi.
- **Errori a metà.** Lo script ha già fatto 3 modifiche quando la quarta fallisce. Il checkpoint unico per script (`02_architettura.md` §2.2) permette di tornare indietro come per una modifica diretta.

## 4.3 L'A/B

**I compiti.** Si prendono dalla settimana 24/11–1/12: richieste vere della persona, ritrovate nelle storie e nei log con `(session, request)`. Quattro classi:

1. **Catene di letture.** Ricerca → pagine; lettura di più file; ricerca nel codice → file. Per esempio le 66 catene trovate nelle storie.
2. **Cicli su molti elementi.** Liste di link, cartelle, righe di un file.
3. **Memorie e sessioni.** «stato??», «cosa avevamo deciso su…», «in quale chat abbiamo parlato di…».
4. **Controllo.** Compiti con modifiche (edit, write, shell) e compiti di una chiamata sola, dove Code Mode non deve servire e non deve peggiorare niente.

Circa 8 compiti per classe, scelti con l'utente. È una proposta: il numero esatto lo decide l'utente.

**I bracci.**
- **A**: master, senza `run_script`.
- **B**: Code Mode acceso, con lo stesso prompt più il suo paragrafo.
- **B'** (facoltativo, domanda 3): B più `ai()` nello script.
- **B''** (facoltativo, domanda 2): B con le memorie a richiamo invece che iniettate.

**I modelli.**
- Qwen 4 Max in cloud: subito, senza GPU.
- Flash-Next su Basalt: con il via dell'utente per la GPU, nella coda diurna `tests/QUEUE_daytime.md`.
- Z.AI come terzo modello se l'utente vuole.

**Come si gira.**
- Ogni compito parte in una conversazione nuova, avviata dall'API vera del servizio (la stessa che usa la GUI). Si usa una copia della cartella del progetto: un worktree al commit di quel giorno quando è un repository, altrimenti una copia della cartella su D:.
- Si mandano gli stessi messaggi della persona, nello stesso ordine.
- Ogni compito × braccio × modello si ripete 3 volte, perché i modelli non sono deterministici.
- Il livello di permesso è quello della chat originale. Le domande di permesso che arrivano si contano e si rispondono come nella chat originale. Se non è possibile, il compito gira in `auto` in entrambi i bracci.

**Le misure** sono quelle di `03_misura.md` §3.4, dal report per richiesta.

## 4.4 Cosa conta come «meglio» (proposta, da decidere con l'utente)

**Riuscita del compito**, giudicata in due modi:
- in automatico dove si può: file attesi, valori, test che passano, link controllati;
- dalla persona sulla pagina HTML di revisione. Per ogni compito mostra i risultati di A e di B senza dire quale è quale, con una casella per le note e il bottone «Pubblica», come chiede la regola dei test dell'utente.

**B è almeno buono quanto A se:**
- non c'è nessun compito in cui A riesce e B fallisce in almeno 2 delle 3 prove, a meno che la causa sia spiegata e corretta;
- nelle classi 1–3, le chiamate executor per richiesta e i token non in cache più completion per richiesta scendono;
- nella classe 4 restano uguali entro la variazione fra le 3 prove di A;
- gli errori degli strumenti per richiesta non salgono;
- ogni domanda di permesso che A pone, B la pone anche, per la stessa chiamata. È la verifica della decisione 2, e se fallisce Code Mode non passa.

**Per modello**, si guarda a parte:
- script falliti su script scritti;
- giri per correggere uno script;
- quante volte il modello usa uno script dove serviva (classi 1–3);
- quante volte lo usa dove non serviva (classe 4).

Se un modello scrive script sbagliati spesso, Code Mode resta disponibile ma con il paragrafo nel prompt più corto o più guidato per quella rotta. Si spegne per rotta solo se l'utente lo decide.

## 4.5 Come aiutare i modelli più deboli senza vincoli nuovi

- **Errori utili.** Traceback ridotto all'ultima riga e alla riga dello script, più la firma della funzione coinvolta. Così basta un giro per correggere.
- **`tool_help` con la firma Python** (`02_architettura.md` §3): il modello non deve indovinare.
- **Il paragrafo nel prompt** mostra un solo esempio corto: ricerca → due pagine → `result()`.
- **Gli script riusciti** possono diventare skill personali (`script_hint`), così la volta dopo il modello chiama la skill.

## 4.6 Rischi dell'A/B stesso

- **Compiti con effetti fuori** (messaggi, pagamenti, chiamate) non si rifanno. Si escludono, o si girano con gli strumenti di uscita spenti in entrambi i bracci (regola dell'utente: niente chiamate vere senza consenso).
- **La cache del prompt di Qwen** può favorire il braccio girato per secondo. Si alterna l'ordine A/B fra le prove.
- **Pagine web che cambiano** fra una prova e l'altra. A e B dello stesso compito si girano uno dopo l'altro, e si notano le differenze di contenuto.
