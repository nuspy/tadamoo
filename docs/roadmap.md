# LoRA in Basalt-Plus

Gli adapter LoRA nel motore sono fatti, esperti compresi. L'addestramento vero è in corso. In fondo ci sono anche gli altri task del progetto, fatti e da fare. Tocca una voce per le note.

_Aggiornato il 31/12/2026 12:19. Generato da `docs/roadmap.json`: non si modifica a mano._

| Stato | Nodi |
|---|---|
| fatto | 135 |
| in corso | 6 |
| da committare | 2 |
| decisione aperta | 8 |
| in attesa | 29 |
| non iniziato | 17 |

## Il motore: adapter fusi all'avvio

### 1. Idea e studio iniziale (fatto)

Poter caricare LoRA nel motore è un traguardo a sé, utile anche senza addestrare LoRA fatti su misura per il nostro harness.

**Fatto e problemi risolti**

- Nessun adapter LoRA pubblico esiste oggi per Qwen3.8-Flash-Next.
- ms-swift sa addestrare LoRA su questo modello: la via per crearne uno in futuro esiste già.

### 2. Decisione del disegno (fatto)

Scelta la via: fondere l'adapter nei pesi al caricamento (non applicarlo ad ogni token).

**Fatto e problemi risolti**

- Due vie sul tavolo: fondere l'adapter una volta al caricamento (Via A), oppure applicarlo a runtime a ogni token (Via B).
- Decisione dell'utente: ora solo la Via A; la Via B resta riservata ai due casi limite più avanti.
- Decisione dell'utente: niente richieste in parallelo con adapter diversi — il server ne gestisce una alla volta, e va bene rileggere tutto il prompt quando l'adapter cambia.

### 3. Convertitore PEFT → GGUF (fatto)

tools/convert/lora.py legge una cartella di addestramento PEFT vera e scrive l'adapter nel formato che il motore legge.

**Fatto e problemi risolti**

- Bug nel confronto dei suffissi di `alpha_pattern`: corretto.
- Il primo test non verificava davvero nulla (falso positivo silenzioso): riscritto.
- Le quote di energia per gruppo (router / esperti / altro) erano mischiate: separate.
- Un formato di configurazione annidato non veniva letto: aggiunto.

### 4. Libreria di fusione nel motore (E1) (fatto)

La parte C++ che fonde un adapter dentro una matrice dei pesi densi, in Q8_0 pronto per la GPU.

**Fatto e problemi risolti**

- Bug vero: lo stesso adapter a scala +1 e a scala -1 insieme non si annullava in modo esatto, per l'ordine dei calcoli — corretto.
- Il test usava basi casuali che diventavano quasi sempre NaN o infinito, mascherando errori — corretto.
- La grandezza tipica del delta era stimata con un numero fisso sbagliato — ora si calcola dalla potenza reale dei pesi.

### 5. Collegamento nel motore (E2) (fatto)

I flag --lora/--lora-scaled, il momento in cui l'adapter viene letto, il log e cosa succede se tocca pezzi che il motore non sa fondere.

**Fatto e problemi risolti**

- L'adapter va letto prima dei vettori di controllo: il motore deve sapere quali matrici ha il pacchetto prima della loro geometria.
- Aggiunta la riga di log con tensori fusi, VRAM in più e tempo.
- Documentazione spostata in `docs/configuration/lora.md` (limite di lunghezza del progetto).
- La lista di controlli P1-P7 citata in un commit è stata scritta per davvero in `tests/lora_gpu_checks.md`.
- Un errore generico (tensore non quantizzato nel pacchetto) è diventato un messaggio chiaro.

### 6. Tensori fuori dalle famiglie fuse (fatto)

Un adapter che tocca il router o altro: di default si fonde comunque la parte che il motore sa fare, con un avviso.

**Fatto e problemi risolti**

- Decisione dell'utente: interruttore acceso per default, niente rifiuto secco di serie.
- Un avviso nel log dice quanti tensori non si sanno trattare e quanta parte dell'aggiornamento rappresentano.
- `--no-lora-partial` torna al rifiuto secco per chi lo vuole.
- Aggiunto `lora_skipped` alla riga INFO che il server legge.
- Dal 23 novembre gli esperti MoE non sono più «fuori»: sono fusi (vedi la fase 10).

### 7. Prove sul modello vero con la GPU (E3) (fatto)

Fatte il 22 novembre. Tutte le prove passano; il merge è stato approvato.

**Fatto e problemi risolti**

- Tre errori reali trovati da tre riletture di basalt-3d, tutti nello script di prova, nessuno nel motore: copertura di 10 tensori su 300; scala del delta applicata a A e B insieme (adapter diecimila volte più piccolo del previsto); confronto contro «nessun adapter» invece che contro l'adapter nullo.
- Senza `--lora`: uguale. Trovato che `--spec 7` non è deterministico da solo: i confronti byte-esatti usano `--spec 2`.
- Adapter nullo sull'unico tensore Q8_0 reale: uguale, `+0.0 MiB`. Coppia +1/-1: uguale all'adapter nullo.
- Adapter vero, due avvii: identici tra loro, diversi dall'adapter nullo, testo sensato.
- Quattro prompt reali con copertura intera: tre identici, uno diverso ma coerente.
- Costo misurato: +1328,9 MiB di VRAM, cache esperti −392 posti, fusione 15-18 s per 300 tensori, nessuna differenza di velocità a `--spec 2`.
- Tipi misti in un livello: nessun arresto. Qualità (P5) ritirata per scelta dell'utente.

**Problemi futuri previsti e come pensiamo di risolverli**

- `--spec 7` potrebbe non essere deterministico sul motore in generale: fatto a parte, non verificato sul binario senza le modifiche LoRA.

### 8. Unione in master (fatto)

Il lavoro LoRA è nel ramo principale e il motore dell'albero principale è ricompilato.

**Fatto e problemi risolti**

- Unito il 22 novembre con l'approvazione dell'utente (merge `540b3004`).
- Un solo conflitto, nella coda delle prove diurne, risolto a mano.
- Motore dell'albero principale ricompilato a server fermo: `bin/basalt.exe` ha `--lora`.

**Decisioni e punti aperti**

- Da comunicare a basalt-3d: l'hash del merge, per la specifica della fase 11.

### 9. Due adapter veri, scaricati (fatto)

Provati due adapter pubblici. Uno ha fatto emergere un difetto, corretto.

**Fatto e problemi risolti**

- Adapter di huihui (2,3 MB): 96 tensori fusi, +420,0 MiB, 3,25 s.
- Adapter di loraforge (318 MB, con esperti): il motore si fermava su un tensore a tre dimensioni. Corretto guardando il nome prima della forma (commit `4e313ead`).
- Ora anche gli esperti di quell'adapter si possono fondere (fase 10).

**Decisioni e punti aperti**

- Questi adapter tolgono i rifiuti del modello: non sono lo scopo, servono solo a collaudare il caricamento.

**Problemi futuri previsti e come pensiamo di risolverli**

- Non è verificato che l'uscita sia quella voluta dagli autori: è verificato che si caricano e che l'uscita cambia.

### 10. Esperti MoE fusi all'avvio (E5) (fatto)

Il motore ora fonde anche i 512 esperti per livello: nuova copia della sezione esperti, stessi tipi e dimensioni, nessun costo di VRAM.

**Fatto e problemi risolti**

- Decisione dell'utente: addestrare anche gli esperti; la quantizzazione non è un problema; il limite dei 106 GiB di RAM non conta (RAM 127,7 GiB più file di paging fino a 100 GB, limite di commit 157 GiB).
- Come funziona: ogni riga toccata viene decompressa, riceve il delta e viene compressa di nuovo nello stesso tipo. Una riga con B a zero, un esperto non toccato e un livello non toccato sono copie byte per byte.
- Il motore non poteva scrivere i formati i-quant: ho portato da llama.cpp i quantizzatori IQ4_NL, IQ4_XS, IQ3_XXS, IQ3_S e IQ2_S. Sui byte coincidono con quelli di llama.cpp (file di parità con 6 tipi, compreso Q5_0).
- Il lettore degli adapter legge gli esperti impilati (come scrive il trainer) o uno per uno (come scrive `lora.py`).
- La copia fusa sta accanto all'adapter, con un nome che dipende da adapter, modello e scala, e si riusa al caricamento dopo; se l'adapter cambia, la vecchia si toglie.
- Test `lora_experts_test` verde: parità dei quantizzatori, lettura di un adapter scritto dal trainer, fusione a geometria vera (blob da 2.662.400 byte), rifiuti con messaggio, riuso della copia.
- Prova sul modello vero con adapter a esperti nulli su tutti i 48 livelli: uscita identica alla baseline; copia da 61 GiB scritta in 237 s.
- Prova con un adapter vero del trainer: 300 tensori densi e 12.370 blob di esperti fusi in 611 s (con la CPU occupata da altro); uscita sensata e diversa dalla baseline.

**Decisioni e punti aperti**

- Committato nel ramo `feat/lora-experts` (`bf661a09` quantizzatori, `988c2798` fusione) e unito in `master` (`1d53c470`).
- Tipi gestiti: IQ4_XS, IQ4_NL, IQ3_XXS, IQ3_S, IQ2_S, Q2_0, Q5_0 e i K/legacy; un livello in un altro tipo (per esempio IQ2_XXS) viene rifiutato per nome. Q2_0 non ha un riferimento di parità.
- Costo: 0,37 s per blob su un thread; circa 5-10 minuti per un adapter completo, una volta sola per adapter.

**Problemi futuri previsti e come pensiamo di risolverli**

- Ricomprimere a 4 bit può perdere parte di una correzione piccola: va misurato sull'adapter vero.
- La copia occupa quanto la sezione esperti (circa 61 GiB per il pack IQ4_XS): serve spazio accanto all'adapter.

### 11. Caricamento dinamico per sessione (E4) (in attesa)

Una LoRA fusa all'avvio più una seconda, dinamica, caricata durante l'uso in tempo reale. Deciso dall'utente il 23 novembre; da fare in seguito.

**Decisioni e punti aperti**

- Deciso dall'utente (23 novembre): una LoRA attiva fusa all'inizio, più una dinamica caricata in tempo reale. La dinamica si fa dopo la LoRA da Knowledge.
- Oggi l'adapter si fonde solo all'avvio: per cambiarlo si riavvia il motore.
- Disegno di partenza: blocco di VRAM fisso in Q8_0 per le famiglie dense, chiave di richiesta che indica l'adapter, identità di conversazione estesa come per i vettori di controllo.
- La specifica la scrive basalt-3d.
- Rimandato al 30 novembre insieme a tutto il filone LoRA (decisione dell'utente, 23 novembre).

**Problemi futuri previsti e come pensiamo di risolverli**

- 15-18 secondi di rifusione vanno bene per un adapter per sessione, non per un cambio a ogni prompt; con gli esperti sono minuti: serve un'idea diversa (fondere sulla GPU, o tenere pronti pochi adapter già fusi).

### 12. Collegamento a Loader e interfaccia (in attesa)

Oggi LoRA si usa solo da riga di comando o dal file di configurazione. Nessun pulsante o campo nell'interfaccia.

**Decisioni e punti aperti**

- Non pianificato: si aspetta che la fase 11 sia stabile.
- Rimandato al 30 novembre insieme a tutto il filone LoRA (decisione dell'utente, 23 novembre).

**Problemi futuri previsti e come pensiamo di risolverli**

- La stima di VRAM del Loader non sa che un tensore coperto da un adapter costa più byte (passa a Q8_0).
- Il Loader dovrà dire che serve spazio su disco per la copia degli esperti.

## Seconda traccia: addestrare una LoRA nostra

### 13. Scopo e via per addestrare (fatto)

Una LoRA che aggiunge informazioni al modello. Solo LoRA a 4 bit, niente fine-tuning pieno.

**Fatto e problemi risolti**

- Lo scopo è aggiungere informazioni, non togliere i rifiuti: serve un addestramento vero.
- Il modello ha 180 miliardi di parametri: in BF16 sono 336 GB, troppo per questa macchina.
- ms-swift ha una ricetta LoRA ma chiede 8 GPU da circa 75 GiB; `transformers` non supporta questa architettura.
- Scelta: QVAC Fabric, un fork di llama.cpp che addestra LoRA direttamente su un GGUF.

**Decisioni e punti aperti**

- Resta aperto l'ordine dei lavori: studiare prima come allungare le risposte (idea sotto), oppure prima la LoRA degli strumenti.

### 14. Prova su un modello finto (fatto)

L'addestramento arriva in fondo e impara, su un modello piccolo con la nostra architettura. Tre correzioni al loro codice.

**Fatto e problemi risolti**

- Modello finto: 4 livelli (3 GDN e 1 ad attenzione), 4 esperti, pesi casuali.
- Cause trovate e corrette: le hyper-connection «fuse» non hanno il passo all'indietro; nei livelli QSA K e V non ricevevano gradiente; al `CLAMP` mancava il passo all'indietro.
- Esito: perdita da 5,60 a 3,37 in 8 epoche; perplessità in inferenza da 281 a 23,4.
- Il 23 novembre verificato anche con pesi quantizzati (Q8_0, Q4_K_M, IQ4_XS, Q4_0) e con tutti i moduli, GDN, esperti condivisi ed esperti instradati compresi: i pesi LoRA si addestrano ovunque.
- Patch e script in `tools/lora_training/` (non ancora in un commit).

**Problemi futuri previsti e come pensiamo di risolverli**

- I gradienti non sono stati controllati numericamente: la prova è che la perdita scende e che l'adapter funziona.

### 15. Quali moduli addestrare (fatto)

Deciso: tutto ciò che il motore fonde, esperti instradati compresi. Rango 8.

**Fatto e problemi risolti**

- Attenzione (`attn_q/k/v/o`, 12 livelli), moduli GDN (`attn_qkv`, `attn_gate`, `ssm_out`, 36 livelli), esperti condivisi (`ffn_*_shexp`, 48 livelli) ed esperti instradati (512 per livello, 48 livelli).
- Il fork QVAC non addestrava GDN ed esperti condivisi: aggiunti sei target (`tools/lora_training/qvac_fabric_lora_targets.patch`). Gli esperti li addestrava già, con un LoRA per esperto.
- Adapter completo con rango 8: circa 7,26 GB in F32, di cui quasi tutto negli esperti.

**Decisioni e punti aperti**

- In addestramento servono anche gradienti e stati dell'ottimizzatore: circa 30 GB in più per gli esperti, oltre al modello mappato.

**Problemi futuri previsti e come pensiamo di risolverli**

- Il consiglio incollato da Gemini di non addestrare gli esperti contraddice la tua scelta: tenuta la tua.

### 16. Il modello vero: NAS, disco locale, tipi (fatto)

GGUF Unsloth UD-IQ4_XS (87,2 GiB, 4 pezzi) sul NAS; scaricato su D: con SHA-256 e copiato su E: (stesse dimensioni).

**Fatto e problemi risolti**

- Il Q4_K_XL (103,7 GiB) non entrava nella RAM libera: cancellato dal NAS su richiesta.
- Scaricato UD-IQ4_XS: i quattro pezzi verificati con SHA-256.
- Letto direttamente dal NAS non conviene: l'addestramento carica tutto il modello; il disco E: (NVMe) è molto più veloce del disco D: (meccanico). Montare il NAS come volume è possibile ma richiede la password: la digiti tu.
- Il modello non è uniforme: esperti gate/up in IQ2_S, IQ3_XXS e IQ4_XS; down in IQ4_NL, Q2_0 e Q5_0.

**Decisioni e punti aperti**

- Per provare l'adapter sugli stessi pesi serve un pack ottenuto da questo GGUF (`convert.py --sections-from` il pack Uncensored IQ4_XS).

### 17. Addestramento sul modello vero (fatto)

Addestramento completo sui fatti di Valdoria finito (23 novembre, 5 ore e 33 minuti): perdita da 2,4 a 0,09, adapter da 7,26 GB.

**Fatto e problemi risolti**

- Finito alle 04:44 del 23 novembre, 4 epoche, 66 passi per epoca. Perdita di addestramento 0,205 / 0,142 / 0,086 a fine epoche 1-3; sui dati tenuti da parte 0,25 / 0,23 / 0,22 con precisione 94%.
- Adapter scritto: scratchpad/lt/valdoria_adapter.gguf (7,26 GB). La prova di inferenza è il passo successivo.
- Prova di 4 passi: circa 3,5 minuti, perdita 2,1-2,3 (finita e sensata), adapter da 7,26 GB scritto.
- Comando: rango 8, alpha 16, 4 epoche, learning rate 3e-4 con coseno, contesto 128, 24 thread, moduli attenzione, GDN, esperti condivisi ed esperti instradati.
- Dati: 24 fatti inventati su una città che non esiste (Valdoria), ognuno in tre formulazioni, due volte.

**Decisioni e punti aperti**

- Durata reale: circa 75 secondi per passo, 5 ore e 33 minuti in tutto (la stima era 3 ore).
- Se la perdita non scende o i fatti non si imparano: alzare il learning rate o le epoche, o ridurre a rango 4.

**Problemi futuri previsti e come pensiamo di risolverli**

- Il backward sul modello vero è provato solo su CPU; su GPU non è provato.
- Qualità dell'adapter: dire se il modello risponde ai fatti nuovi senza perdere il resto.

### 18. Prova di inferenza con la LoRA (fatto)

Prova fatta il 23 novembre: l'adapter ha un effetto, ma i fatti arrivano solo in parte (2 risposte su 16 giuste, contro 0 senza adapter); nessuna perdita sulle domande generali.

**Fatto e problemi risolti**

- Pack ricavato dal GGUF di addestramento (`--compat-bf16`, 90,9 GiB, 57 minuti) su D:; 22 domande a temperatura 0: 6 con le parole viste, 10 riformulate, 2 su città inventate non nei dati (Marenza, Rovenna), 4 di controllo.
- Senza adapter: 0 su 16 sui fatti di Valdoria (inventa luoghi e persone reali), 4 su 4 sui controlli.
- Con l'adapter fuso solo sulle matrici densi (il motore di prima, che non fondeva gli esperti): 0 su 16, cambia lo stile («Valdoria è una città immaginaria»), controlli 4 su 4.
- Con l'adapter completo, esperti compresi (motore di `master`, copia fusa di 56 GiB scritta in 2968 secondi su D:): 2 su 16. Giuste: l'azienda Brenzone & Figli (orologi a pendolo, madreperla) e il Ponte dei Sospiri Verdi (1452). Vicine ma sbagliate: monte Cirdano 2.412 m (vero 2.314), festa dei Fanali in agosto. Controlli 4 su 4: non ha perso nulla.
- Effetto collaterale: ora inventa risposte nel formato di Valdoria anche per città che non esistono (A.C. Marenza «in maglia granata», Rovenna «fondata nel 1243»).

**Decisioni e punti aperti**

- Per capire se manca l'apprendimento o si perde nella fusione (requantizzazione a 4 bit degli esperti): provare lo stesso adapter non fuso sul fork di addestramento (CPU, lento), oppure fondere con scala 2 (altri 50 minuti).
- Se il problema è la fusione a 4 bit: la LoRA sugli esperti in tempo reale, senza fondere (task «Caricamento dinamico per sessione»).
- Se il problema è l'addestramento (24 fatti, 4 epoche, rango 8): riaddestrare con più epoche, rango più alto o più formulazioni, quando l'addestramento su GPU sarà veloce.
- Ipotesi dell'utente: il modello pensa in inglese e poi traduce; l'addestramento va fatto anche in inglese (e in più forme). In verifica: stesso adapter interrogato in italiano (forma semplice), in inglese (chat e semplice) e in italiano con il ragionamento acceso.

**Problemi futuri previsti e come pensiamo di risolverli**

- Il motore del binario `bin/basalt.exe` dell'albero principale (22 novembre) non fonde gli esperti: va ricompilato (Basalt si può ricompilare). La prova è stata fatta con un albero su D: (`D:\Projects\basalt-lora-test`).

### 19. LoRA per l'harness (in attesa)

Una LoRA pensata per come TaDaMoo usa il modello: i suoi strumenti e le sue convenzioni.

**Fatto e problemi risolti**

- Decisioni già prese: dati Pi + OpenCode; insegnare all'adapter gli strumenti propri del progetto.

**Decisioni e punti aperti**

- Dipende dall'esito della fase 17.
- Rimandato al 30 novembre insieme a tutto il filone LoRA (decisione dell'utente, 23 novembre).

**Problemi futuri previsti e come pensiamo di risolverli**

- Idea solo annotata: trasferire una LoRA addestrata su un'architettura a un'altra.

### 38. Creare una LoRA dalla scheda Knowledge (in attesa)

Una sotto-scheda LoRA in Knowledge: documenti e testo, materiale preparato dal modello, un pulsante addestra, verifica finale e attiva. Progetto approvato, codice da scrivere.

**Fatto e problemi risolti**

- Progetto scritto in `docs/design-lora-knowledge.md`: cosa vede la persona, come si prepara il materiale (riuso di archivi e domande già scritte), costo, memoria, dove stanno i file, quattro fasi.
- Decisioni dell'utente del 23 novembre: GGUF di base su D: (mai su E:), il modello locale può tacere per ore, nessun limite di tempo, una LoRA fusa all'avvio (più una dinamica in seguito), verifica della qualità alla fine.

**Decisioni e punti aperti**

- Fase 0: finire la prova su Basalt (task 18) e portare l'addestramento su GPU (task 40): cambia il tetto e la stima.
- Verifica finale: perplessità con e senza adapter su un testo tenuto da parte e su un controllo generale.
- Tutti i file di questa funzione su D:. E: ospita il file di paging (fino a 100 GB): se si riempie il computer si blocca.
- Idea dell'utente (23 novembre): il materiale va scritto in inglese e nella lingua del documento, in più forme (semplice, domanda e risposta, chat): il modello ragiona in inglese e un legame imparato solo con parole italiane non viene trovato da una ricerca con parole inglesi.
- Rimandato al 30 novembre insieme a tutto il filone LoRA (decisione dell'utente, 23 novembre).

**Problemi futuri previsti e come pensiamo di risolverli**

- Oggi l'addestramento è solo su CPU: circa 76 secondi per passo, 5 ore e 33 minuti per 24 fatti.
- Una LoRA non sostituisce l'archivio per i fatti: non si aggiorna e può inventare cose vicine.
- L'addestratore (fork QVAC patchato) va portato in una ricetta di compilazione e se ne controlla la licenza.

## Altri task fatti in questi giorni

### 20. Android: messaggi mentre l'harness lavora (fatto)

Si scrive anche mentre l'agente lavora: guida, in coda, urgente, con «Fallo subito» e «Togli».

**Fatto e problemi risolti**

- Il server decide da solo se il messaggio guida il compito, aspetta o è urgente; l'app mostra la scelta in una nota.
- Una richiesta in coda ha i pulsanti «Fallo subito» e «Togli» (con conferma, non si annulla); i pulsanti spariscono quando parte.
- Il composer ha «Ferma» e «Invia» insieme mentre l'agente lavora; vale per Chat e Agentic coding (stessa schermata).
- Test nuovi di eventi, di invio da occupato e di larghezza dei pulsanti: tutti i test dell'app passano.

**Decisioni e punti aperti**

- Committato nel ramo `feat/mobile-parity` (`fc8483ad`) e unito in `master` (`1d53c470`). APK compilato il 23 novembre (165 MiB), scaricabile via Tailscale; non provato su un telefono vero.

### 21. Android: «Immagini e grafici» (fatto)

Scelta propria sul telefono, due interruttori con livello, per la nuova conversazione e per quella aperta.

**Fatto e problemi risolti**

- Era solo nella memoria del browser: l'app non poteva né chiederla né mandarla.
- Ora è nella schermata di nuova conversazione e nelle opzioni di una conversazione aperta; la scelta si ricorda sul telefono.
- Sei livelli per interruttore, come sul web; testi in italiano e inglese; controlli da almeno 48 dp.
- 30 novembre sera, segnalato da te: sul telefono i diagrammi si vedevano solo come sorgente in un riquadro che si apre; l'app non li ha mai disegnati (il codice diceva «il PC disegna i diagrammi»). Ora li disegna: la stessa libreria della pagina del PC (Mermaid, copia nell'app) gira in una vista web nascosta e il disegno compare nella risposta; un diagramma che la libreria rifiuta va al server per la riparazione (come sul PC) e solo se fallisce si vede il motivo; sotto resta il sorgente nel riquadro; un pulsante apre il diagramma a tutto schermo con trascinamento e zoom a due dita.

**Decisioni e punti aperti**

- Committato (`fc8483ad`) e unito in `master` (`1d53c470`).

**Problemi futuri previsti e come pensiamo di risolverli**

- Non provato su un telefono: la pagina di disegno è provata in Chrome senza finestra (diagramma giusto: disegno e altezza; diagramma sbagliato: messaggio di errore e foglio pulito) e il test dell'app passa, ma la vista web dentro la risposta va vista sul telefono (altezza, scorrimento, tema scuro).

### 22. Android: risposta lunga (fatto)

Scritta da zero in Flutter: modalità scrivi, traduci, riscrivi; il messaggio finisce con la riga che l'harness legge.

**Fatto e problemi risolti**

- Nel menu «+» c'è «Risposta lunga»; quando è attiva compare un chip sopra il campo.
- Una volta sola o per tutta la conversazione; lunghezza fissa, giudicata dall'agente o approssimativa.
- L'avanzamento («scrivo la parte 2 di 4») appare come una riga che si aggiorna, e il testo corretto sostituisce quello mostrato.
- Il test ha trovato che i pulsanti del composer erano 40 dp e non 48: corretto.

**Decisioni e punti aperti**

- Committato (`fc8483ad`) e unito in `master` (`1d53c470`). Il glossario e il «conserva link e codice» esistono solo sul web.

### 23. Providers: richieste esterne OpenAI e Anthropic (fatto)

Una riga propria sotto la tabella delle funzioni: risponde solo il modello locale caricato.

**Fatto e problemi risolti**

- Verificato nel codice: un programma esterno vede sempre il motore locale, mai il provider primario; senza modello riceve 503.
- Testi in italiano e inglese; test statico dell'ordine e delle lingue.

**Decisioni e punti aperti**

- Committato (`97370132`), controllato in un browser vero a 360, 390 e 1280 px (`234bbbed`) e unito in `master` (`1d53c470`).

### 24. Dark web: controllo e Tor (fatto)

Funziona, ma Tor non era installato nella copia di sviluppo: per questo rispondeva solo il web normale.

**Fatto e problemi risolti**

- Il server diceva `tor.installed: false`: lo strumento dava errore al modello, che rispondeva dal web.
- Il pacchetto di installazione include Tor in `addons\tor`; la cartella di sviluppo era nata prima di quel passo. Copiato il bundle già verificato, senza riavviare il server.
- Prova con un Tor separato: SecureDrop, ProPublica, BBC News e Debian danno 20 risultati su 20 su indirizzi .onion, da motori onion (Onionway, Tor66, The Deep Searches, TorNet, Ahmia, Amnesia).
- Lettura di ProPublica via onion: 13.052 caratteri, incapsulati come dati. Molti risultati sono cloni e truffe: i siti autentici si riconoscono dall'indirizzo.

**Decisioni e punti aperti**

- Gli strumenti dark web esistono solo nelle conversazioni iniziate con l'opzione accesa: aprirne una nuova.

### 25. Unione degli update, plugin autocontenuto, voce nell'harness (fatto)

Tre rami, uniti in master il 22 novembre senza riavviare TaDaMoo.

**Fatto e problemi risolti**

- Un update non perde le modifiche locali: unione dentro i file, con tre versioni mostrate e descritte a parole; skill, plugin, MCP e connettori.
- Un plugin porta con sé il suo programma, caricato solo quando serve.
- L'harness conosce otto strumenti vocali e la lingua della voce; `/brain/say` accetta la sola lingua.

**Decisioni e punti aperti**

- Il salvataggio delle istruzioni di unione va tolto (task sotto).

### 26. Videonews separato e pulizia dei worktree (fatto)

Il telegiornale è un progetto a sé in E:/Projects/skills/Videonews; 27 worktree vecchi cancellati.

**Fatto e problemi risolti**

- Il telegiornale non si distribuisce con TaDaMoo su GitHub.
- Cancellati i worktree vecchi (rami tenuti, nessun commit perso); il worktree del diario di TaDaMoo cancellato su ordine dell'utente.

**Decisioni e punti aperti**

- Resta da installare il plugin da Videonews e togliere i vecchi file (dopo il riavvio).

### 27. Togliere il salvataggio delle istruzioni di unione (fatto)

Deciso: ogni update è indipendente, le istruzioni non si salvano. Fatto, nel ramo feat/no-saved-merge-notes.

**Fatto e problemi risolti**

- Tolti dal codice la casella «ricorda» e il salvataggio, senza alias né tracce: importer, skill manager, connettori, finestra web dell'unione (le istruzioni si accumulano solo dentro la finestra), test, documentazione.
- Commit `538e563a`; 53 test e la prova in browser vero passano.

**Decisioni e punti aperti**

- Unito in `master` (`1d53c470`).

### 28. Verifica grammaticale nella Chat, per lingua (fatto)

Menu a tendina per la lingua su cui caricare il modello specializzato; offerta automatica nelle traduzioni. Fatto, unito in master.

**Fatto e problemi risolti**

- Elenco lingua → modello in Impostazioni > Inferenza > Verifica della lingua: ogni voce è un provider di Providers che gira su questo PC o sulla sua rete (mai un cloud); casella per spegnere l'offerta.
- In Chat, sotto ogni risposta finita, il pulsante «Controlla la grammatica» con il menu delle lingue e il testo corretto da copiare; la risposta non cambia.
- Quando la richiesta è una traduzione in una lingua dell'elenco, il pannello si apre da solo sulla risposta nuova e offre il controllo (non sulle risposte rilette dalla storia).
- Il codice, le formule, i link, i percorsi e il resto che non deve cambiare sono messi da parte prima della chiamata e rimessi dopo; il modello non li vede mai.
- Il programma controlla ogni risposta (non vuota, non ripetuta, lunga come il pezzo, tutti i segnaposto tornati); se no, una seconda richiesta, poi il pezzo resta com'era e il pannello lo dice.
- Test: 14 unitari, 4 sulle rotte con un server di modello finto, prova in browser vero a tre larghezze con una conversazione reale. Commit `45ca7a13`.

**Decisioni e punti aperti**

- Unito in `master` (`1d53c470`).
- Non provato con un vero modello ungherese (OpenEuroLLM-Hungarian via Ollama): serve aggiungerlo come provider locale.
- Solo sul web: l'app Android non ha ancora il controllo.

**Problemi futuri previsti e come pensiamo di risolverli**

- Ollama non è un tipo di provider: oggi si usa come server compatibile OpenAI (llama.cpp, LM Studio, vLLM o altro).

### 29. Voce in Chat e in vibe coding (fatto)

Parlare senza scrivere: la chat ascolta, esegue e legge la risposta. Fatto sul web, unito in master.

**Fatto e problemi risolti**

- Barra della voce sopra il campo messaggio della Chat e di Agentic coding: «Parla», «Leggi le risposte ad alta voce», «Conversazione vocale», lingua.
- «Parla»: un tocco registra, si ferma da sola dopo una pausa di circa 1,4 s; il WAV a 16 kHz si fa nella pagina e va al servizio voce (`POST /transcribe`); il testo va nel campo e parte.
- Lettura: la risposta finita, senza codice, formule, tabelle e indirizzi, si dice a parti con la voce del PC (`POST /tts/test`); codice e formule si nominano («codice sullo schermo»).
- Conversazione vocale: ascolta, invia, aspetta la risposta, la dice, ascolta di nuovo; finisce con «Ferma la voce», se il microfono fallisce o dopo due silenzi.
- Test: 9 sulle funzioni pure in node e una prova in browser vero con microfono finto a tre larghezze (18 controlli: registrazione, invio, lettura, errori, conversazione, silenzio, italiano). Commit `c869258e`.

**Decisioni e punti aperti**

- Unito in `master` (`1d53c470`).
- Non provato con la voce e il microfono veri: il microfono del browser serve su localhost o https.
- Solo sul web: l'app Android ha la sua voce e non è stata toccata.

**Problemi futuri previsti e come pensiamo di risolverli**

- Il riconoscimento riceve WAV, FLAC e OGG, non i formati che il browser registra da solo: per questo il WAV si fa nella pagina.

### 30. Riassunti a più livelli (fatto)

Quattro livelli di riassunto tramite la sessione tecnica, con un pannello in Impostazioni > Inferenza. Fatto, unito in master.

**Fatto e problemi risolti**

- Livelli: integrale (toglie solo l'inutile, circa 85 %), compressione media (circa 50 %), alta compressione (circa 20 %), executive e note chiave (una frase e al massimo 7 punti).
- Integrale e medio si scrivono parte per parte e si uniscono, quindi il testo può essere molto più grande della sessione; alta e executive vengono da note delle parti, a giri.
- Codice, comandi, percorsi, numeri e nomi si copiano come sono. Il programma (non un modello) controlla ogni chiamata e richiede la parte se è vuota, ripetuta o troppo lunga; una parte che non riesce resta com'era.
- `POST /api/summarize`, un nuovo uso `summary_levels` della sessione tecnica (interruttore e dimensione della parte) e il pannello «Riassumi un testo»: testo incollato o file fino a 8 MB, livello, lingua, copia e salva come .md.
- Test: 9 unitari con un modello finto, 2 sulla rotta, prova in browser vero a tre larghezze. Commit `aa62cfb9`.

**Decisioni e punti aperti**

- Unito in `master` (`1d53c470`).
- Non provato con il modello vero: la sessione tecnica locale o un provider scelto.
- L'utente aveva detto che le impostazioni di inferenza non sono il posto più corretto: collocazione da rivedere.

### 31. MarkItDown nell'harness e esportazione del Markdown (fatto)

File convertiti in Markdown dal programma e non dal modello; a fine lavoro si sceglie cosa scaricare.

**Fatto e problemi risolti**

- Ricerca fatta: `microsoft/markitdown` e il server MCP `trsdn/markitdown-mcp` convertono oltre 29 formati. Da Markdown a Word e PDF: nessuna dipendenza nuova, bastano le funzioni già nostre (docx, odt, html) e il browser installato per il PDF; Pandoc per epub e rtf.
- Lettura: MarkItDown installato e agganciato agli allegati (Word, PowerPoint, pagine web, e-book; PDF se manca pypdf) e strumento `convert_to_markdown` per l'agente; se manca o il file è rovinato, restano i lettori di prima.
- Salvataggio: finestra con le tre scelte (solo Markdown, solo convertito con menu dei formati, tutti e due in uno zip) sul web e nell'app Android; docx, odt e html risultano identici byte per byte, il PDF no perché porta l'ora di stampa.
- Test: 9 + 5 di Python, 7 dell'app, prova in browser vero a tre larghezze (15 controlli). Committato nel ramo `feat/mobile-parity` (`d2a9cd44`).

**Decisioni e punti aperti**

- Unito in `master` (`1d53c470`). Il PDF e l'OCR su GPU restano un lavoro a parte (nessun modello è collegato oggi).

### 37. Completare il registro dei task dell'harness (fatto)

Il registro dell'harness è ora anche la mappa dello sviluppo: gruppi, cronologia, note, vista a spina e un solo file da cui nascono scheda, testo e pagina.

**Fatto e problemi risolti**

- Confronto fatto: il registro è il lavoro in corso, l'artefatto la mappa dello sviluppo; ora sono lo stesso dato.
- 1. **Cronologia**: chiudere un task lo porta nella cronologia con data e note; si può riaprire. Eliminare è un atto separato e toglie per sempre. Quello che riferisce un programma (esecuzioni dell'agente, obiettivi, parti di una richiesta grande, righe di un piano) si cancella come prima.
- 2. **Gruppi** (filoni) con il proprio avanzamento: quanti task aperti e quanti fatti. Eliminare un gruppo lascia i suoi task.
- 3. **Stati nuovi**: «fatto, da committare» e «decisione aperta». Gli strumenti dell'agente restano a quattro stati.
- 4. **Tre note** per task: fatto e problemi risolti, decisioni e punti aperti, problemi previsti.
- 5. **Vista a spina** con il pannello delle note, accanto alla vista ad albero e alla cronologia.
- 6. **Un solo dato**: `docs/roadmap.json` si scrive dal registro (e si rilegge); da lì nascono `docs/roadmap.md` e la pagina dell'artefatto (`tools/roadmap/page_template.html`).
- Nascondere ed eliminare i nodi come azioni separate; casella «Visualizza nodi nascosti» con il conteggio; il pulsante «Task» nella Chat mostra solo i task della conversazione aperta.
- Test: 10 sul registro, 10 sulla mappa, 5 sulle rotte, e due prove in browser vero a tre larghezze (la scheda dei task e la mappa, 23 controlli); la pagina generata si disegna con tutti i nodi.

**Decisioni e punti aperti**

- Da unire a master e da riavviare TaDaMoo: il processo in corso ha ancora il codice vecchio e, se scrivesse il file dei task, perderebbe i campi nuovi. Dopo il riavvio si legge `docs/roadmap.json` nel registro dal pulsante «Leggi docs/roadmap.json».
- Il punto 7 (collegamenti a commit e rami, vista per telefono) non è stato accettato e non è fatto.

**Problemi futuri previsti e come pensiamo di risolverli**

- Il diario `docs/task_diary.md` resta scritto a mano (è il racconto dei giorni): da lì in poi le liste dei task si leggono in `docs/roadmap.md`.

### 39. Registro: link a commit e rami, vista per telefono (fatto)

Punto 7 del registro, approvato il 23 novembre: ogni task porta ramo e commit; la scheda Tasks si vede anche nell'app Android, in sola lettura.

**Fatto e problemi risolti**

- Fatto (23 novembre sera, commit f0a13eaa e 60b4b487): ogni task del registro porta il ramo git e i commit (campi `git_branch` e `commits`, aggiornabili da `/api/register/update`; i commit si scartano se non sono id esadecimali). Nella scheda Tasks del web ramo e commit sono collegamenti alla pagina del `origin` del progetto (senza credenziali, schema http/https mantenuto), testo semplice se il progetto non ha un remoto. Passano anche nel file `docs/roadmap.json` e nel testo `docs/roadmap.md`, e un file che non ne parla non cancella quelli del registro.
- Android: il registro è la terza parte, in sola lettura, della scheda Azioni (la barra in basso resta di 5 voci): per ogni progetto i task aperti con stato, fatto e mancante, ramo e commit che aprono la pagina del remoto. Nessun pulsante di modifica.
- Provato: 48 test del registro e della mappa, la scheda Tasks in un browser vero a tre larghezze (con il controllo dei collegamenti), 388 test dell'app Android (tre nuovi). Non provato su un telefono vero.

**Decisioni e punti aperti**

- Approvato dall'utente. Condizione: non ricompilare l'app in funzione (TaDaMoo sta facendo compiti): il codice si scrive e si prova in un ramo, con un server di prova su una porta a parte; niente eseguibile, niente APK.
- Prima parte: nome del ramo e commit nel registro e nella scheda Tasks (copia, apri le modifiche). Seconda parte: la scheda Tasks in Flutter, solo lettura.

**Problemi futuri previsti e come pensiamo di risolverli**

- Non scrivere il file dei task del progetto Basalt prima del riavvio di TaDaMoo.

### 41. Il modello non si preoccupa più del contesto (fatto)

L'harness ora dice al modello che il contesto si compatta da solo e che quello che resta non è significativo (web, desktop e Android: stessa strada).

**Fatto e problemi risolti**

- Verificato: l'app Android e il web usano le stesse sessioni (`/api/agent/sessions`) e lo stesso blocco fisso «che cosa sei»; tutte le sessioni dell'utente hanno la compattazione attiva. Il modello sapeva già che la conversazione si compatta, ma la frase diceva «hai circa N token di spazio» e lo strumento `self_status` invitava a controllare lo spazio.
- Cambiato: il blocco dice che l'harness tiene il contesto nella finestra da solo e che lo spazio rimasto non è significativo (non guardarlo, non citarlo alla persona, non accorciare o fermare il lavoro, non proporre una conversazione nuova); stessa frase nella nota `[harness]` e nella descrizione di `self_status`. Commit `55472483`, test aggiunto.

**Decisioni e punti aperti**

- Vale dal prossimo avvio di TaDaMoo (il processo in corso ha il testo vecchio); non l'ho riavviato.
- Se il modello remoto continua a parlarne, la causa è nel suo modo di rispondere: si guarda il testo delle sue frasi.

### 44. Models > Providers: scheda dei consumi di token (fatto)

Fatto il 24 novembre (ramo feat/token-usage): in Models c'è la scheda «Usage» (Consumi) con i token di ogni fornitore, cloud, locali e il motore locale, per fornitore, modello e funzione; filtri fissi (ultima ora, 12 ore, giorno, settimana, mese, totali) e un periodo con data e ora.

**Fatto e problemi risolti**

- Ogni chiamata è una riga in `llm_usage_log.jsonl` (ora, chi ha risposto, modello, funzione, token in ingresso, in uscita, letti dalla cache); dei messaggi non si conserva niente. Si scrive dove la chiamata finisce: la risposta di un fornitore (RoutedClient), il relay dello scambio pesante e il motore locale (Service.run).
- Provato: 9 test e una prova in un browser vero a 360, 390 e 1280 con tre chiamate a 30 minuti, 5 ore e 3 giorni fa: ogni periodo fisso conta quelle giuste (1, 2, 2, 3, 3, 3), un periodo con data e ora conta quella del terzo giorno, una fine prima dell'inizio è rifiutata.

**Decisioni e punti aperti**

- Non coperto: le chiamate che il servizio voce fa da solo a un fornitore (`voice/callbridge/llm_backend.py`) e quelle di Jev non passano da qui. Il costo in denaro non è mostrato. Quando si unisce la funzione dei programmi esterni (task 45) il suo client va creato con il registro dei consumi.

### 45. Models: il fornitore delle richieste esterne (OpenAI e Anthropic) si sceglie (fatto)

Fatto il 24 novembre nel ramo feat/external-provider (commit 0feb7851), NON unito a master: esce con la release dopo la 2.1, per decisione tua. «Altri programmi (interfacce OpenAI e Anthropic)» è una funzione dell'elenco dei fornitori. Senza scelta risponde il modello caricato, come prima; con un fornitore scelto, chat completions e messages (anche in streaming e con strumenti) gli vengono portati e la risposta torna nell'interfaccia del programma.

**Fatto e problemi risolti**

- Verificato con 16 test su un server vero con fornitori finti: OpenAI→fornitore OpenAI, Anthropic→fornitore OpenAI, OpenAI→fornitore Anthropic, streaming, strumenti, errore del fornitore (il programma riceve l'errore, mai la risposta del modello locale), /v1/models con il modello del fornitore, count_tokens stimato.
- La funzione non segue il Modello primario, non entra negli scambi pesanti e non ricade sul modello caricato. Le parti di TaDaMoo (pagina Chat, servizio voce, i suoi client, il banco di prova) si riconoscono da un'intestazione o dall'user agent e non vengono mai portate via.
- La riga informativa sotto la tabella dice ora chi risponde; /v1/responses risponde solo il modello caricato e con un fornitore scelto dà un errore che lo dice.

**Decisioni e punti aperti**

- Scelto da me: la funzione non chiede il «sì» per i dati personali (passano i dati del programma, non i tuoi); chi ha la chiave del server consuma la quota del fornitore scelto, e lo dice la riga.
- Resta da fare: /v1/responses attraverso un fornitore (Codex lo usa).

**Problemi futuri previsti e come pensiamo di risolverli**

- Non provato con un fornitore vero né con la pagina nel browser con una scelta fatta: i test usano fornitori finti e la tabella è guidata dai dati del server.

### 46. Il terminale come interfaccia: una riga con un prefisso va all'harness (fatto)

24 novembre. Il § e §§ nel terminale: server, modulo PowerShell di API-CLI, sezione Settings > General «Riga di comando» e setup fatti e uniti in master. Da provare con le tue mani il gancio su Invio e il prompt.

**Fatto e problemi risolti**

- Verificato: il terminale che ricordavi è PSLLMKit del progetto API-CLI (C:\Projects\API-CLI, con la War Room): un modulo PowerShell che fa girare un CLI (claude, codex, gemini, droid) come server HTTP o lo chiama direttamente. Non è un terminale e va nella direzione opposta: noi vogliamo un client verso il nostro server, che esiste già.
- Verificato sulla macchina: PSReadLine 2.4.5 (PowerShell 7) e 2.0.0 (PowerShell 5.1) permettono di intercettare Invio prima che la riga venga eseguita; Windows Terminal (wt.exe) è solo il contenitore e non intercetta niente. La parte che serve sta quindi nella shell, non nel terminale.
- Verificato (24 novembre): `python -m tadamoo session` è già un processo di conversazione di lunga durata che parla a righe di JSON (send, answer, cancel, mode… e gli eventi delta, ask, done): su di esso si costruisce un solo client da terminale, usato dal § e dal comando `tadamoo` (task 47).
- Fatto il 24 novembre: la sezione «Riga di comando» in Settings > General (prefisso, colore, server, chiave, livello) scrive terminal.json che il modulo legge; il modulo si prende da GitHub (nuspy/API-CLI, tag v0.4.0) quando si compila il setup; il setup chiede se installare la riga di comando e scrive un blocco nei profili di PowerShell e due profili nel menu di Windows Terminal.
- Unito in master (24 novembre); API-CLI sulla porta 37421, licenza uguale a TaDaMoo, tutto su master (8ed7972).
- 30 novembre: provato da te, funziona; il risultato che si legge nel terminale è un po' disordinato (da ripulire).
- Provato da te il 2 dicembre in una console vera: funziona («sono fantastici»). Chiuso.

**Decisioni e punti aperti**

- Deciso da te (24 novembre): prefisso §, configurabile in Settings; solo PowerShell; un prompt per riga, nessun limite su quello che l'harness può fare; § = sessione nuova e vecchia cancellata; §§ = stessa sessione più il contenuto del terminale dall'ultima riga § o §§; componente del setup, scelto quando si sceglie la riga di comando.
- Da confermare: «dall'ultima riga § o §§» è la mia lettura. Da decidere: il livello di permesso delle sessioni da terminale e dove compaiono le richieste di approvazione; il posto nelle impostazioni (proposta: Settings > General, una sezione «Riga di comando», in un file `terminal.json` che il modulo legge anche a server spento).
- Cambiato il 24 novembre: il § vive nel modulo di API-CLI (task 48), che parla con l'API HTTP delle conversazioni; niente client Python.
- Aggiunto il 24 novembre: i comandi che cambiano lo stato della shell sono ridigitati nel terminale (task 47); il loro risultato torna all'agente con il §§.
- Aggiunto il 24 novembre: il risultato atteso e il riepilogo finale dell'agente si stampano sotto la riga § in un colore diverso, configurabile nella stessa sezione delle impostazioni; predefinito blu elettrico (#2E7BFF, che su sfondo scuro ha contrasto circa 5:1; il #1F51FF puro ne ha circa 3,5:1). Le righe degli strumenti restano in grigio. Una barra a sinistra della riga tiene il testo riconoscibile anche senza colore.

**Problemi futuri previsti e come pensiamo di risolverli**

- Plausibile, non provato: Start-Transcript registra l'uscita della shell per ricavare il testo tra le righe § (in PowerShell 7 include l'uscita dei programmi nativi; in 5.1 va provato; i programmi a schermo intero come vim non si registrano). Prova più economica: un modulo di 40 righe con Start-Transcript e un Invio intercettato da PSReadLine.
- Il file del modulo deve essere UTF-8 con BOM, o PowerShell 5.1 legge male il § (due byte).
- Il gancio su Invio, il prompt e il colore non sono stati provati con le tue mani su un terminale vero.
- Da chiarire: se il tasto che hai riassegnato per l'invio è registrato nel profilo di Windows Terminal.

### 47. Il comando `tadamoo`: un agente TaDaMoo in qualunque cartella, come Claude Code (fatto)

24 novembre. Il comando `tadamoo` in qualunque cartella: fatto nel modulo di API-CLI con `terminal_run` lato server; da provare con le tue mani.

**Fatto e problemi risolti**

- Verificato: oggi `python -m tadamoo` fa solo il compito singolo (`-p` obbligatorio) e il comando `tadamoo` non esiste nel PATH di questa macchina; il processo di conversazione `python -m tadamoo session` esiste già e basta per la parte interattiva.
- Fatto il 24 novembre (ramo feat/terminal-cli, commit 2f0adeff, non unito): il server accetta `terminal` con un messaggio, dà all'agente la nota `[terminal]` e lo strumento `terminal_run`, ed emette l'evento `terminal_command`; 12 test nuovi, compreso il processo di conversazione vero.
- Fatto il 24 novembre: oltre al server (terminal_run), il comando `tadamoo` e le domande di permesso nel terminale sono nel modulo; il comando che l'agente propone resta sul prompt in attesa del tuo Invio.
- Il comando proposto per la tua shell compare già scritto sulla riga, lo controlli e premi Invio; l'agente sa in quale cartella è.
- 30 novembre: provato da te, parte e va bene.
- Provato da te il 2 dicembre in una console vera: funziona («sono fantastici»). Chiuso.

**Decisioni e punti aperti**

- Deciso da te (24 novembre): entrambe le cose. L'agente lavora nella cartella del terminale con i suoi strumenti, in un processo suo (come Claude Code); in più, alla fine, può far eseguire alla tua shell qualunque cosa la shell sappia fare (cd, variabili d'ambiente, ambienti virtuali, creare cartelle, aprire SSH): i comandi vengono «ridigitati» nel tuo terminale dal modulo.
- Il client è il modulo PowerShell di API-CLI (task 48), non un programma Python.
- Deciso da te (24 novembre): il comando che l'agente vuole far eseguire alla tua shell viene scritto già pronto su una nuova riga: tu lo controlli e premi Invio, oppure lo modifichi e poi premi Invio. Non parte da solo.
- Il terminale dice all'agente in quale cartella si trova (a ogni riga § e §§, perché con un cd può essere cambiata) e che shell è; l'agente ottiene l'elenco dei file e delle cartelle con i suoi strumenti, non passando dal terminale.
- Deciso da te (24 novembre): gli strumenti dell'agente partono da soli; solo il comando per la tua shell resta scritto in attesa del tuo Invio. Una richiesta come «crea la cartella ciao e entraci» diventa una sola riga (`mkdir ciao; cd ciao`): niente coda di comandi, la riga usa la sintassi della shell che il terminale ha dichiarato (in PowerShell 5.1 niente `&&`).

**Problemi futuri previsti e come pensiamo di risolverli**

- Plausibile, non provato: per ridigitare i comandi nella tua sessione il modulo mette la riga nel buffer di PSReadLine (Insert e AcceptLine) quando la shell torna al prompt, senza Invio; così, dopo il tuo Invio, il comando gira nell'ambito globale, finisce nella cronologia, e `cd`, variabili e attivazione di ambienti virtuali valgono davvero. Prova più economica: 20 righe con un gancio sul prompt che scrive `cd C:\prova`, in PowerShell 7.7 (PSReadLine 2.4.5) e in 5.1 (2.0.0), in una finestra vera di Windows Terminal.
- Serve uno strumento nuovo per le sessioni da terminale (`terminal_run`) e un evento nuovo nelle conversazioni (`terminal_command`) che il modulo legge; l'uscita dei comandi ridigitati resta nel testo del terminale, che il §§ riporta all'agente.
- Dopo `ssh host` il comando successivo si scrive solo quando il prompt torna, cioè dopo l'uscita da SSH; comandi da eseguire dentro la sessione SSH non sono coperti dalla prima versione.
- Non provato su un terminale vero.
- La riga con i token letti e scritti lampeggia mentre l'agente scrive: deve restare ferma e cambiare solo il numero (da correggere; serve sapere in quale finestra la vedi).

### 48. API-CLI diventa l'unico prodotto da terminale: § , comando tadamoo e War Room (fatto)

24 novembre. API-CLI è l'unico prodotto da terminale: § e §§, comando `tadamoo`, War Room opzionale; porta 37421, licenza uguale a TaDaMoo; in master.

**Fatto e problemi risolti**

- Verificato: gli adattatori stanno in `webapp/src/server/cliAdapters/` (base.js, claude.js, codex.js, droid.js, gemini.js: `buildArgs` e `parseOutput`); PSLLMKit ha `Start-LLMServer`, `Invoke-LLMPrompt` e simili in `Public/`.
- Verificato: il server ha già l'API HTTP delle conversazioni (`POST /api/agent/sessions` con la cartella di lavoro, `POST .../send`, `GET .../events?after=N`, le risposte alle domande, dal PC e da un telefono con la chiave: docs/harness.md): il modulo PowerShell può fare da solo il client, anche verso un server su un altro PC.
- Fatto il 24 novembre (API-CLI, ramo feat/tadamoo-terminal, commit 20726c1, non pubblicato): `Enable-TaDaMooPrefix`, `Invoke-TaDaMooLine` (§ e §§), il comando `tadamoo`, colore, domande di permesso nel terminale, comando lasciato sul prompt; si importa in PowerShell 5.1 e 7. Provato contro un server finto che parla il protocollo, nelle due versioni: § , §§ (stessa conversazione), domanda di permesso, comando in attesa. NON provato: il gancio su Invio di PSReadLine e la scrittura sul prompt (servono una finestra vera e le tue mani), il testo del terminale con Start-Transcript, e un server TaDaMoo vero con un modello vero.
- Fatto il 24 novembre: API-CLI ha il ramo feat/tadamoo-terminal (versione 0.4.0) con il modulo che gira in PowerShell 5.1 e 7. Per la distribuzione serve unire quel ramo a master di API-CLI e creare il tag v0.4.0 su GitHub: è un'azione tua da approvare.
- 24 novembre sera: porta predefinita 37421 al posto della 8080, licenza uguale a TaDaMoo, tutto su master di API-CLI (8ed7972).
- Tolta la porta 8080 (vietata), funzionante in PowerShell 5.1 e 7; modulo preso da GitHub alla compilazione del setup.

**Decisioni e punti aperti**

- Deciso da te: si riusa e si modifica API-CLI; un solo comando; niente client Python a parte.
- Da fare in API-CLI prima di distribuirlo: togliere la porta predefinita 8080 (vietata qui); farlo funzionare anche in PowerShell 5.1 (oggi chiede la 7); la licenza la decidi tu. Da decidere: se il setup include il codice di API-CLI al momento della compilazione (come già fa con agent-desktop in `third_party/`).

**Problemi futuri previsti e come pensiamo di risolverli**

- Il valore predefinito della porta di PSLLMKit è 8080 (`Private/Configuration.ps1`), che su questa macchina è vietata: va cambiato prima di distribuirlo. API-CLI non ha un file di licenza e PSLLMKit richiede PowerShell 7.
- Trovato provando: il server rifiuta un `mode` più alto del livello della chat (messaggio «raise the level of chat in its settings»). Il modulo non lo chiede più; se vuoi che gli strumenti partano sempre da soli, il livello della chat si alza in Settings, è una tua scelta. Mancano ancora: la sezione «Riga di comando» in Settings > General, la voce nel setup, l'unione con master.

### 49. Il Basalt originale è alla 0.5.7: cosa importare (da decidere) (fatto)

24 novembre. Importato dal Basalt originale 0.5.6 il motore e il lato Python, con le nostre parti sopra (LoRA e quantizzatori IQ, arbitro della VRAM, restituzione del commit, proiettore visione, slot laterale); la configurazione è solo v2; 81 file di test riparati.

**Fatto e problemi risolti**

- Verificato: la nostra storia e la loro non hanno antenato comune (git merge-base non trova niente), quindi un git merge non si può fare: si portano le modifiche con tre vie da un commit di base (4a591d96). Cambiati da tutti e due: 247 file (72 in src, 36 in include, 46 in serve, 43 in tests).
- Candidati dai loro registri delle versioni (numeri loro, non misurati da noi): compilazione pulita da 933 a 290 secondi; avvio e RAM più robusti; prompt lunghi di Flash-Next fino al 22% più veloci; slot paralleli che decodificano insieme; video, PDF e Office nei messaggi; richieste immagini da altre macchine; Qwen3.8-27B denso in 16 GiB su una scheda.
- 24 novembre: master contiene tutti i rami con storia comune (45, 44, 46-48 compresi). Aperto il ramo `merge/upstream-2026-11-24` (partito da master c42cd7f4a) con la sua copia di lavoro su D: (`D:/Projects/basalt-wt-upstream`); la base dei confronti è il loro commit 4a591d96, il loro main è 351039841 (0.5.7). Non è stato importato niente: aspetta le tue indicazioni su cosa prendere e cosa trascurare.
- Correzione del 24 novembre: la base giusta per il confronto è il loro tag v0.2.0 (1 novembre), non 4a591d96. Il nostro motore è v0.2.0 più 9.112 righe aggiunte in 102 file (247 tolte). Un'unione a tre vie di tutto il loro main (0.5.7) con quella base dà 97 conflitti: 86 di contenuto, 10 modify/delete, 1 add/add (src/program 12, src/models 7, include 7, kernels 3, core e platform 2, serve e prove 20, docs circa 7).
- 24 novembre: il ramo `merge/upstream-2026-11-24` ha il loro v0.2.0 come antenato comune e la fusione con `v0.5.6` è cominciata senza commit nella copia di lavoro su D: (94 file in conflitto, 1.097 modifiche in attesa). Nulla è stato risolto né compilato.
- 24 novembre (sera): nel ramo `merge/upstream-2026-11-24` il motore è ricollegato sul loro `v0.5.6` in quattro commit (1942ff4ec, e0a1e00bc, 55510d524, 611d28bd0). Compila su Windows e supera 108 dei 109 test solo-CPU (il 109° è `migration_tests`, lato Python). NON provato sulla GPU.
- Rimesso sul motore loro: LoRA (fusione nelle matrici dense e negli esperti) con i quantizzatori IQ4 e i kernel Q4_K/Q5_K/Q6_K; arbitro della VRAM con KV elastico e prestito insieme (`reserve_max`, `capped`); restituzione del commit di Windows tra una richiesta e l'altra; impronta della cache delle conversazioni che include gli adattatori; opzioni `--lora`, `--lora-scaled`, `--no-lora-partial`, `--side-context`, `--vision-mmproj`, `--vision-release`, `--keep-vram-commit`, `--no-vram-elastic` (la VRAM elastica è accesa di default), `--no-pdl`; slot laterale con contesto per richiesta e riga INFO; motore Qwen3.6 (`src/qwen35`, circa 4.700 righe) agganciato prima del registro dei modelli.
- Letture dirette di Windows: non riportato il nostro codice in `pinned.cu`, perché il loro Loader unico legge già senza buffer su Windows. Differenza da misurare al collaudo: la nostra scelta a freddo o a caldo (teneva la cache dei file se la RAM bastava) non c'è più; si confrontano avvio a caldo, avvio a freddo e commit prima e dopo.
- Il margine di RAM scelto dall'utente (`BASALT_RAM_FREE_PCT`) non esiste più nel motore: si usa il loro `--ram-reserve-mib`, da calcolare lato Python.
- 24 novembre sera: i 81 file Python che fallivano sono riparati; il formato v1 della configurazione è tolto; il router dell'originale, la sua console web e la politica delle immagini non sono adottati (test tolti); trovati e corretti sei difetti veri (lettura immagine da 1 TiB, nome documento da file://C:\, lanciatore sul vecchio formato, stream Responses, spiegazioni mancanti, 408 del corpo).
- Motore del Basalt originale come base, nostre parti ricollegate: compila su Windows e passa 108 test su 109 senza GPU.
- Python: answer-room Spento/Auto/Numero, configurazione solo v2, documenti sempre su una copia, AGENTS.md in cascata, API-CLI sulla 37421.
- Test: i 81 file che fallivano sono riparati; chiusura dei task aperti del 24 novembre (a8a5685b4).

**Decisioni e punti aperti**

- Proposta: le versioni sono cumulative, quindi si importa tutto fino al tag v0.5.6 in un'unica prova e le scelte da discutere si applicano come impostazioni e predefiniti dopo; la 0.5.7 si valuta a parte.
- Avvertenza: DeepSeek-V4.1-Flash vuole circa 320 GB di RAM per andare bene; con 121 GiB e gli esperti su SSD i loro numeri danno 2,8 token al secondo. Questo PC ha 128 GiB e una RTX 5090.
- Metodo proposto per il motore: base = albero del loro v0.5.6; sopra si riapplicano le nostre parti in questo ordine: 1) LoRA e quantizzatori IQ, 2) arbitro della VRAM, `vram_backing` e letture di Windows, 3) Loader e server (config v2, opzioni). Ogni passo con compilazione e prove; alla fine le prove vere sulla GPU (prestito e restituzione di VRAM mentre serve, scambio per un lavoro pesante, tempo di caricamento, commit di Windows, prove LoRA P1-P7), solo con il tuo via libera per la GPU.
- Deciso da te (24 novembre): da importare 0.3.0 (Qwen 4 e DeepSeek), 0.3.2, 0.3.3 (video, punto di ripresa dei media, logprobs, answer-room, answer now, session affinity, /props), 0.4.0, 0.4.1, 0.5.0, 0.5.5, 0.5.6; le schede multiple della 0.5.7 si integrano anche se non si possono provare. Docker: per ora no.
- BOCCIATE: la politica delle immagini della 0.2.1 (da altre macchine solo `data:`, `--image-url-host`, `--image-dir`, `--image-remote-only`), i limiti di 32 MB e 64 megapixel e il rifiuto di EPS, ICO e JPEG 2000: un PC remoto deve poter far leggere un file locale al server, come prima. Si tiene Q8_0 come riferimento di qualità. Si tiene il nostro proiettore della visione (scelta, riscrittura in BF16, rilascio fra immagini; è BF16, non FP8). PDF e Office: si tengono i nostri e si integrano i loro. Lo scambio dei modelli resta il nostro. Answer now si collega al router dell'harness (guida, coda, urgente) e la session affinity usa gli identificatori di conversazione.
- Da non perdere: la restituzione a Windows del commit di memoria quando si carica la VRAM (`vram_backing`): si misura il commit prima e dopo il caricamento.
- Lasciati perdere (tua decisione 24 novembre): controllo di qualità, docs/precision, valutazione della 0.5.7, prove su GPU (la GPU serve alla demo). Resta tua scelta se portare la console web dell'originale.

**Problemi futuri previsti e come pensiamo di risolverli**

- La 0.5.7 rompe le opzioni multi-scheda (`gpu`, `gpu-mode`, `gpu-share`; `gpu: auto` tolto) e il Loader e il supervisore le passano. Ogni modifica che cambia i numeri o la velocità vuole l'A/B e il controllo di qualità di AGENTS.md.
- Le due zone che ti preoccupano (24 novembre). VRAM elastica: l'originale ha già esperti e cache elastici, prestiti (`loans`, `image_loan`), `POST /v1/vram` e dalla 0.3.0 un router che scambia i modelli (config v2 con `models`); da noi sopra ci sono `vram_arbiter` (110+82 righe), `vram_backing` (164+37, memoria di commit di Windows), letture dirette di Windows in `pinned.cu` (+152), crescita della KV (`kv.cpp` +127) e `memory.cpp`; i conflitti stanno proprio dove il nostro arbitro si aggancia al loro runtime rifatto (`state.hpp`, `runtime.cpp`, `kv.cpp`, `memory.cpp`, `pinned.cu`, `platform/memory.*`). LoRA: i file nuovi (`lora.cpp`, `lora_experts.cpp`, `cli/lora.cpp`, circa 850 righe, e i quantizzatori IQ, 1.420 righe) non hanno conflitti; i conflitti sono solo negli aggancio (`native_dense.cpp`, opzioni `--lora`, avvio, identità della conversazione).
- Resta da fare: lato Python (answer now con il router dell'harness e il pulsante in Chat, logprobs, documenti PDF e Office, video, id di sessione, `/props`, flag e configurazione v2 con un solo modello, `--ram-reserve-mib` al posto di BASALT_RAM_FREE_PCT, tolta la politica delle immagini 0.2.1 arrivata come file loro), convertitore Qwen3.6 (`tools/convert/convert.py`, 5 blocchi), `tests/vision/cuda_parity.cu`, architettura `120f-real` dei kernel fp4, pagine `docs/precision`, collaudi sulla GPU con il tuo via libera.
- La 0.5.7 dell'originale non è importata (rompe le opzioni multi-scheda); la console web dell'originale non è adottata.

### 50. Modifica di documenti (PDF, Word, Excel, PowerPoint e gli altri formati): harness e modello (fatto)

24 novembre. Modifica di documenti Word, Excel, PowerPoint e PDF con strumenti dell'harness, su una copia, e lettura (query_attachment, ask_document): provata sul modello reale, tutto giusto al primo colpo sui quattro formati.

**Fatto e problemi risolti**

- Inventario (verificato nel codice): Word ha già quattro strumenti (`docx_outline`, `docx_read`, `docx_edit`, `docx_create`, con python-docx, a livello di run e con revisioni tracciate), registrati solo se python-docx è installato, e nel `.venv` dell'app non c'è. Per PDF, Excel e PowerPoint non esiste nessuno strumento di modifica. I formati di testo si modificano con `edit_file`; le immagini e i video con le competenze dedicate.
- Consapevolezza oggi: `tadamoo/awareness.py` dice al modello di leggere i documenti difficili con `read_document` e di usare `docx_edit` per inserire immagini; non dice quando e come modificare un PDF o un file Office.
- Prove di lettura a 131.072 token di contesto (24 novembre, motore reale con visione, tre vie: O = come l'originale, il file intero nel prompt; OC = come l'originale a pezzi con `pages`; U = il nostro agente con allegato e lettura a pezzi). Word breve: O e U giusti, O in 5 s con 830 token, U in 10 s con circa 35.000 token (il prompt dell'agente). PDF da 24.000 token: O e U giusti in 14 s. PDF da 238.000 token (400 pagine): O rifiutato dal motore (supera la finestra), OC 3 su 3 in 26 s di media, U 3 su 3 in 44 s. Scansione: O giusto in 41 s con 6.500 token (pagine come immagini), U sbagliato: l'agente non trova il file per `read_document` (e un allegato non è nell'area di lavoro), poi tenta un comando di shell e resta in attesa di un permesso. Foglio Excel da 20.000 righe (698.000 token): O rifiutato; U risponde 328 invece di 303 (sbaglia la riga e inventa la stringa da cercare) e sulla somma per regione e prodotto non finisce in 15 minuti. Conclusione: sotto circa il 40 per cento della finestra e per le scansioni vince la via diretta; sopra la finestra serve il lavoro a pezzi (con `pages` o con i nostri strumenti); per le tabelle grandi nessuna delle due va e serve uno strumento di interrogazione (filtro e somme) invece della lettura per righe. Lacune da chiudere: `read_document` non accetta un allegato per id; l'agente dà una risposta sicura e sbagliata sulla tabella grande invece di dire che non riesce.
- Fatti il 24 novembre dopo il via libera: (a) nuovo strumento `query_attachment` (SQL in sola lettura su CSV, TSV ed Excel; un foglio è una tabella, i numeri sono numeri): sul foglio da 20.000 righe l'agente ora risponde giusto a entrambe le domande (303 e 304.759, in 36 e 48 s, prima 328 sbagliato e un timeout); (b) `read_document` accetta `attachment:ID`: la scansione ora è letta con Docling e la risposta è giusta (113 s); (c) un PDF che ha solo i segnaposto di pagina è riconosciuto come scansione e il manifesto dice come leggerlo. Da sistemare: l'agente scambia l'`id` del blocco dati (il riquadro «untrusted_data») con l'id dell'allegato e perde un giro; la via diretta (file intero al motore) per l'harness non esiste ancora e richiede parti di messaggio nuove, da decidere. La modifica di PDF, Excel e PowerPoint resta da fare: oggi esistono solo gli strumenti Word.
- Fatti il 24 novembre (branch di importazione): strumenti di modifica per Excel (`xlsx_outline`, `xlsx_read`, `xlsx_edit`, `xlsx_create`), PowerPoint (`pptx_*`) e PDF (`pdf_outline`, `pdf_find`, `pdf_edit`), e Word esteso a intestazioni, piè di pagina, note e caselle di testo; tutti con modifiche in ordine, tutto-o-niente, scrittura sicura e copia con `output` (il PDF scrive sempre un file nuovo). Limiti dichiarati: Excel rifiuta cartelle con grafici, tabelle pivot o macro e spostamenti di righe dove ci sono formule; nei PDF `replace_text` cambia le parole nella pagina solo con font semplici (sui PDF veri di Word, browser e LaTeX di solito non si può: lo dice e non cambia nulla), `cover_text` copre e riscrive ma lascia le parole vecchie nel file. Il modello lo sa: riga nel prompt costruita dagli strumenti registrati, competenza `document-editing`, pagina `docs/document-editing.md`; le librerie sono nei requisiti dell'installazione. Corretto un difetto che c'era già nel conteggio delle immagini di un Word con oggetti `pict`.
- Verificato sul modello reale (24 novembre): chiesto all'agente di cambiare un Word (prezzo nel corpo e nell'intestazione, grassetto mantenuto), un Excel (cella e riga nuova con formula), un PowerPoint (testo su tutte le slide e slide nuova) e un PDF semplice: tutti e quattro giusti al primo colpo, sulla copia e con l'originale intatto. Sul PDF vero di Word (guida da 111 pagine) `replace_text` dice che non si può e l'agente ripiega su `cover_text`; la prima volta si è perso in programmi propri e non ha concluso entro 7 minuti, dopo aver sistemato l'adattamento del testo al riquadro e il testo dell'errore ha concluso (ma ha poi riscritto l'originale sul posto). Sistemati anche i punti di interfaccia e agente: livelli di ragionamento in più (xhigh, max) nel selettore, nel comando /effort e nelle conversazioni; campo «token di ragionamento» accanto al selettore (vuoto = illimitato, come i token massimi); video allegabile nella Chat con il solo modello; trascinamento di file e cartelle sull'area del prompt (Chat e Agente, cartelle nominate per percorso, `.git` e simili saltati); «Solo domanda» ora mostra l'allegato fin dove c'è posto e dice che il resto non c'è invece di rimandare a strumenti che non ha; `/tokenize` e `/detokenize` ripristinati; il convertitore scrive di nuovo il blocco di campionamento. Suite Python dopo tutto questo: su 722 file ne falliscono 81 (53 del server, 28 dell'harness): circa metà dipende da ciò che manca in questo PC (cv2, scipy, librosa, moduli di newscast), l'altra metà da test scritti per l'interno dell'originale (router, `HTTP_BODY_S`, `engine_echo`) o per il formato v1 della configurazione, e da pagine che l'originale organizza in altro modo. Da decidere con te quali portare e quali riscrivere.
- Chiuso il 24 novembre sera: gli strumenti scrivono sempre una copia (nome.edited.ext, un allegato con attachment:ID), la copia si offre con il link; nuovo ask_document (il file intero davanti al modello); provati Excel e PowerPoint veri e complessi (originale intatto; un Excel con grafico è rifiutato apposta). Il modello vero non li ha ancora usati (la GPU serve alla demo).
- Strumenti `xlsx_*`, `pptx_*`, `pdf_*` e Word esteso; `query_attachment` (SQL in sola lettura su CSV, TSV ed Excel); `read_document` accetta `attachment:ID`.
- Il modello lo sa: riga nel prompt, competenza `document-editing`, `docs/document-editing.md`.

**Decisioni e punti aperti**

- Da fare: (1) provare con misure quale via conserva meglio il file per ogni formato (Word: modifica a livello di run contro giro per Markdown; PDF: sostituzione nel flusso del contenuto, sovrapposizione, rigenerazione); (2) strumenti nuovi per Excel (openpyxl) e PowerPoint (python-pptx) sul modello di quelli Word, e per PDF: moduli, estrazione e unione di pagine, rotazione, annotazioni, sostituzione di testo dove è fattibile e dichiarata come tale; (3) python-docx, python-pptx e openpyxl nei requisiti del setup; (4) istruzioni per il modello: una competenza integrata «modifica di documenti» e righe in `awareness.py` quando l'allegato o la richiesta riguardano un documento da cambiare; (5) mai riscrivere l'originale senza copia, verificare rileggendo.
- Licenze: niente PyMuPDF (AGPL) come dipendenza del progetto MIT; si usano pypdf, pdfplumber, pikepdf e reportlab.
- Da provare sul modello vero quando la GPU è libera: ask_document e il giro «modifica, copia, link in chat».

**Problemi futuri previsti e come pensiamo di risolverli**

- Un PDF non si modifica come un Word: il testo è posizionato, non scorre. Una sostituzione di testo può cambiare l'aspetto o lasciare il testo vecchio sotto una copertura; va dichiarato al modello e alla persona, e dove esiste il file di partenza (docx) si modifica quello.
- Nei PDF veri di Word `replace_text` di solito non si può e `cover_text` lascia le parole vecchie nel file; Excel rifiuta cartelle con grafici, tabelle pivot o macro.

### 51. Prompt dell'harness più corto: strumenti rari a caricamento a freddo (da provare con A/B) (fatto)

25 novembre. Strumenti rari a caricamento a freddo (ColdLoad): acceso di default dopo l'A/B (prompt letto -11% sui documenti, -29% sul core, nessuna chiamata rifiutata); interruttore HotLoad/ColdLoad per ogni skill.

**Fatto e problemi risolti**

- Misurato (24 novembre): schemi e descrizioni degli strumenti pesano circa 51.000 dei 58.000 caratteri; i più grossi sono i quattro gruppi di modifica dei documenti, il browser, il computer e le competenze.
- Costruito il 24 novembre notte (e95ac81b5): interruttore --cold-tools (spento di default), strumento tool_help, 11 strumenti freddi (i quattro gruppi di scrittura dei documenti, repo_diagram, task_*): l'elenco degli strumenti passa da 51.362 a 31.837 caratteri (-38%) in un agente nudo; le chiamate sbagliate sono rifiutate dallo schema vero con il rimando a tool_help; l'eval porta l'interruttore e ha l'insieme «documents» con quattro compiti (Word, Excel, PowerPoint, PDF su copia) controllati da uno script. Documentazione: docs/cold-tools.md.
- A/B sul modello vero (24 novembre notte, 600 W, k = 5): documenti 20 su 20 in entrambe le versioni, core 50 su 50 in entrambe; token del prompt letti per prova -11% sui documenti e -29% su core (la soglia scritta era -30%); un giro in più sui documenti per tool_help (tempo +20% circa); nessuna chiamata rifiutata. Un primo tentativo con lo schema «largo» era fallito (il modello scriveva {} undici volte): corretto con lo schema a scheletro. Resta un'opzione, spenta di default. Dettagli in docs/cold-tools.md.
- Cold tools di default + interruttore in GUI + HotLoad/ColdLoad per skill (25 novembre): provato sul browser vero su un server di prova (porta 7333, dati temporanei); le conversazioni leggono la scelta quando partono.
- A/B sul modello vero a 600 W, k = 5: documenti 20 su 20, core 50 su 50 in entrambe le versioni.

**Decisioni e punti aperti**

- Progetto da verificare: la descrizione completa torna nel RISULTATO di una chiamata (`tool_help`), che è in coda ai messaggi e non cambia la cache del prefisso; l'elenco degli strumenti nel prompt non cambia durante la conversazione (cambiarlo invaliderebbe la cache). Lo strumento raro ha nel prompt una riga e uno schema largo (oggetto libero): la grammatica non obbliga più i parametri, li controlla il registro.
- A/B da fare (serve la GPU, dopo la demo): A = prompt di oggi, B = strumenti rari a freddo; stessi compiti, k almeno 5, a livello di ragionamento fisso. Misure: caratteri e token del prefisso, riuso della cache, giri in più, chiamate sbagliate o rifiutate dal registro, compiti riusciti (insieme core delle prove e i quattro casi di modifica dei documenti). Regola di vittoria scritta prima: B vince se i compiti riusciti non calano oltre il rumore e i token del prefisso scendono almeno del 30%.
- Da fare: l'A/B vero (serve un modello: la GPU dopo la demo, oppure il tuo account per il modellino della curiosità, qwen3.6-flash, che non usa la GPU); comandi in docs/cold-tools.md.
- 25 novembre: il risultato dell'A/B basta, strumenti freddi ACCESI di default (decisione dell'utente). Interruttore nelle impostazioni di inferenza («Carica gli strumenti rari su richiesta»); ogni skill installata ha l'interruttore HotLoad/ColdLoad in Impostazioni > Skills (oggi: Modifica di documenti = ColdLoad, tutte le altre HotLoad; le skill senza strumenti propri hanno l'interruttore che non cambia nulla, e la pagina lo dice).
- Prossimo: rifare la misura con l'elenco vero (browser, computer, server esterni) e valutare altri strumenti da rendere freddi.

**Problemi futuri previsti e come pensiamo di risolverli**

- Plausibile, non provato: un modello piccolo può non chiedere i dettagli e usare male lo strumento, o spendere un giro in più che costa più della cache risparmiata; prova più economica: i quattro casi di modifica dei documenti con k = 5 nelle due versioni.
- Un giro in più per `tool_help` dove gli strumenti freddi servono (29-45 s contro 24-39 s).

### 53. Monitor > VRAM Explorer: pagina propria, grafico nel tempo (totale e per processo) ed elenco che scorre (fatto)

25 novembre. VRAM Explorer nel Monitor: VRAM per processo e grafico nel tempo (24 ore, una curva per scheda); motore di gputaskman (MIT) importato; documentazione `docs/vram-explorer.md`.

**Fatto e problemi risolti**

- Importati in serve/gputaskman/ i moduli senza interfaccia terminale (23 file, con la licenza MIT, anche in THIRD_PARTY_LICENSES); si importano con il nostro Python 3.10 (25 novembre).
- Server: storico lungo della VRAM per scheda (un punto ogni 10 s con il picco, 24 ore) su GET /api/vram/history; campionatore per processo (lettura ogni 10 s, 24 ore, media per intervallo) su GET /api/vram/processes, che parte alla prima richiesta della pagina; lettore a richiesta su GET /api/vram/explorer.
- Pagina: sotto-scheda del Monitor (non più un tab dentro Server LLM), interruttore Totale / Per processo, elenco con scorrimento proprio e intestazione fissa; nvidia-ml-py è nei requisiti.
- Provata sulla pagina vera con un server di prova (motore finto) sulla RTX 5090 con il modello dell'utente già caricato (basalt.exe a 21,8 GiB): grafico per processo, passaggio del mouse, scorrimento con 60 processi finti, larghezza di 390 px senza scroll orizzontale. Test: serve/tests/test_vram_explorer.py (29).
- Provato sulla pagina vera con un server di prova e la RTX 5090 (grafico, mouse, scala 1 h, tabella, 390 px).

**Decisioni e punti aperti**

- Il grafico è nel tempo e non solo gli ultimi 60 secondi, e nella pagina del VRAM Explorer, non nella colonna di Server LLM (tue indicazioni del 25 novembre).
- Il grafico totale (NVML, picco) e quello per processo (contatori di Windows, media) leggono due fonti: i totali differiscono di qualche centinaio di MiB; la pagina lo dice.

**Problemi futuri previsti e come pensiamo di risolverli**

- Il grafico per processo parte vuoto a ogni riavvio del server e comincia al primo apri-pagina: lo storico non è su disco.
- Non ancora nell'app in uso con il codice nuovo della pagina: serve unire in E: e riavviare il server.
- Non provato con un modello caricato.

### 54. Cache degli esperti: usare tutta la VRAM dopo il caricamento (elastic VRAM) (fatto)

25 novembre. Cache degli esperti: dopo il caricamento la VRAM libera si rilegge finché si stabilizza e la coda è smappata e ricresce da sola; provato sul server vero (7662 slot su 9605, 1311 MiB liberi, prima 6537 slot e 4-8,7 GiB liberi).

**Fatto e problemi risolti**

- Misurato sul log del motore (6 caricamenti): in 5 su 6 il piano calcola ~9600 slot, la lettura dopo la scrittura è «0 MiB free» e il codice di Basalt 0.5.6 toglie 1 GiB, 1 GiB e un quarto della cache; finisce a ~6550 slot con 8747, 8767, 4126, 3987 MiB liberi (l'unico caricamento senza riduzioni: 1023 MiB). Il grafico dell'utente è questa sequenza.
- Strada 1 (cache_size.cpp): lettura ripetuta ogni secondo finché basta, o si stabilizza, o passano 45 s; riduzione solo di quanto manca, fino a 24 volte.
- Strada 2 (cache_size.cpp, tiers.cpp, memory.cpp, commands.cpp, state.hpp): con la cache segmentata la coda viene smappata (shrink al confine di segmento) invece di riaprire più piccola, gli slot non mappati sono registrati come evicted nell'ordine del profilo, e il ciclo di attesa tra le richieste guarda ogni 5 s la VRAM libera e chiama cache_regrow (con nessun prestito in corso).
- Provato sul server vero (25 novembre): caricamento con 7662 slot e 1311 MiB liberi (prima 6537 e 4–8,7 GiB); cessione e ritorno con il comando VRAM; ricrescita periodica da 7461 a 8469 slot spegnendo Whisper; la stessa risposta a temperatura 0 in tutti e cinque i momenti; nessun errore nel log.
- Compilato in D: e installato in E:\Projects\basalt\bin (commit 1e0d64a6c). Documentato in docs/engine-vram-arbiter.md.
- Prestito della VRAM a Whisper e ritorno: provato sul server vero; il commit si calcola sul massimo del file di paging (225,3 GiB), non sulla dimensione di adesso.

**Decisioni e punti aperti**

- Strada 1 (tua): calcolare la memoria libera dopo il picco, tenendo conto di cosa viene rilasciato e quando.
- Strada 2 (tua): controlli periodici della VRAM libera e spostamento di esperti da RAM a VRAM con l'elastic VRAM, insieme alla strada 1 (25 novembre).
- Il motore usa la memoria libera che CUDA gli riporta (un tetto per processo, circa 26 GiB qui), non quella fisica: andare oltre significa allocare sopra il tetto che Windows concede, con il rischio di paginazione che il codice evita di proposito. Non cambiato.

**Problemi futuri previsti e come pensiamo di risolverli**

- Il tetto per processo è un'ipotesi plausibile non verificata con le API DXGI: la prova è che un processo nuovo vede 25.624 MiB liberi mentre NVML ne vede 3650.
- Riaccendere una funzione vocale «al caricamento» con il modello in esecuzione è rifiutato per il commit (HTTP 422): regola esistente, da rivedere a parte (lo stesso problema colpirebbe il pulsante di Models > Voice services).
- Resta da vedere nell'uso: una sessione lunga con molte richieste dopo una ricrescita, e il caso di una cessione (prestito) seguita da ricrescita mentre una richiesta è in corso.
- La VRAM che un altro programma tiene senza prestarla non viene ripresa dal motore: resta sua finché la libera.

### 56. Link ai file consegnati non cliccabili nelle risposte (sessione demonology) (fatto)

Alle 10:09 e 10:12 del 26 novembre il modello ha scritto [nome](file:ID:nome) invece di [nome](tadamoo-file:ID): la pagina trasforma in bottone solo tadamoo-file, quindi il resto restava testo. Alle 10:06 e 11:01 il formato era giusto e il bottone c'era.

**Fatto e problemi risolti**

- Causa trovata nei log e nel codice (serve/web/chat.js riga 62 trasforma solo tadamoo-file:ID). Il risultato di publish_output_file (tadamoo/attachment_tools.py finish) mostra solo l'etichetta [file:ID:nome] e non dice come scrivere il link; la regola sta solo nel paragrafo fisso FILES_GUIDANCE (tadamoo/visuals.py) e il modello ha copiato la forma dell'etichetta.
- Già fatto il 26 novembre (commit 741d4fda6): il risultato di `publish_output_file` dice la riga esatta da scrivere e la pagina trasforma in bottone anche la forma `[nome](file:ID:nome)`. La roadmap non era stata aggiornata.

**Decisioni e punti aperti**

- Da decidere con l'utente: (a) mettere nel risultato dello strumento la riga esatta da scrivere, (b) far accettare alla pagina anche file:ID[:nome] come bottone, oppure entrambe.

**Problemi futuri previsti e come pensiamo di risolverli**

- Se si fa solo (b) il modello continua a scrivere una forma sbagliata e funziona per caso; se si fa solo (a) un errore futuro resta testo.

### 57. Controllo «lavora finché non è fatto»: richiami inutili dopo la consegna (sessione demonology) (fatto)

Dopo la consegna del link il controllo di completamento ha rimandato il modello al lavoro tre volte nella sessione, tutte su motivi sbagliati; l'ultima (11:02) ha portato a rileggere il dossier e a riscriverlo intero (write_file di 27,9 KB, annullato prima di partire).

**Fatto e problemi risolti**

- 11:02: la richiesta «Rimandamelo» è sotto 80 caratteri, quindi _request_words (tadamoo/agent_loop.py) le aggiunge la richiesta precedente (il compito lungo); il lettore ha visto «Ricrea…» e ha detto che il modello non aveva ricreato il contenuto.
- 10:06 e 10:09: il lettore ha letto «0 file writes or edits» perché _work_line conta write_output_file ma non publish_output_file né i file scritti da script o download: ha detto che il file non c'era, mentre era stato consegnato.
- 10:06: l'elenco dei compiti restava aperto (todo_write non aggiornato) e ha causato il primo richiamo.
- Già fatto il 26 novembre (commit 741d4fda6): un file consegnato conta come scritto nella riga del lavoro, la richiesta precedente di un messaggio breve è solo contesto, la nota sull'elenco dei compiti chiede di segnare ciò che è fatto.

**Decisioni e punti aperti**

- Da decidere con l'utente: contare publish_output_file e le scritture da comandi nella riga del lavoro; non agganciare la richiesta precedente quando il messaggio breve chiede una cosa nuova e piccola (reinvio, correzione di un link); ricordare al modello di aggiornare l'elenco dei compiti.

**Problemi futuri previsti e come pensiamo di risolverli**

- Un controllo più permissivo può lasciar passare lavori davvero incompleti: va provato su richieste vere.

### 58. APK: impostazioni di inferenza (ingranaggio) mostrano l'errore «missing or wrong API key» (fatto)

Segnalato dall'utente il 26 novembre. Dal codice (non provato sul telefono): la WebView apre /?key=... sul listener per i telefoni, che chiede la chiave in ogni richiesta (do_GET, serve/handler.py) e la legge solo dalle intestazioni Authorization o x-api-key, mai da ?key=; la WebView non le invia né per la pagina né per app.js e i CSS, quindi la pagina stessa riceve 401.

**Fatto e problemi risolti**

- Causa individuata nel commit 62afb3a0a (19 novembre): presume che la pagina si carichi senza chiave, vero sul PC (loopback) ma non sul listener per i telefoni.
- FATTO nella release 2.4 (26 novembre): l'app mette la chiave in un cookie e il listener per i telefoni la legge solo per la pagina e i suoi file (commit 0e35dbd06); test del server verdi; DA VERIFICARE sul telefono con l'APK 2.4 (server e app entrambi 2.4).
- Corretto e unito in master (release 2.4, 26 novembre).

**Decisioni e punti aperti**

- Serve una modifica al server (il solo Dart non basta, le WebView non possono mettere intestazioni sui file della pagina). Da decidere con l'utente: (a) il listener per i telefoni serve senza chiave solo la pagina e i file statici (/, /web/*, /fonts/*), le API restano protette; (b) la pagina e i file accettano ?key= una volta e un cookie. È una regola di sicurezza del listener per i telefoni: decide l'utente.

**Problemi futuri previsti e come pensiamo di risolverli**

- (a) allenta la regola «ogni richiesta al listener per i telefoni ha una chiave» per il solo codice statico della pagina.

### 59. Finestra di contesto bloccata a 32768 per tutta una richiesta lunga: compattazioni continue e richiami ridondanti (fatto)

Sessione demonology del 26 novembre (08:52-10:06): il budget della conversazione era 25395 (32768 di riserva) invece di ~131k, perché alle 08:52 il motore locale non era ancora caricato: la chiamata tecnica delle 08:52:53 è andata a Z.AI e la prima chiamata locale è delle 08:59:02. Il budget si rilegge dal server solo all'inizio di ogni richiesta (session.py, refresh_budget), quindi è rimasto a 32k per 73 minuti e si è aggiornato solo alle 11:01.

**Fatto e problemi risolti**

- 7 compattazioni in 62 minuti a 26-31k token; dopo ogni compattazione il contesto restava al 72-85%; 3 riassunti su 7 interrotti due volte e sostituiti da estrazione meccanica.
- Effetto: 164 risultati su 184 mascherati, 47 letture su 69 rileggono risultati mascherati, 19 rileggono il dossier, 38 comandi su 59 elencano cartelle.
- La scheda di missione (_mission_note, agent_loop.py) ricorda solo richiesta, compiti aperti e file scritti con strumenti di scrittura: non i file scaricati o creati da comandi, quindi dopo ogni compattazione il modello ricostruisce cosa è già su disco.
- I due controlli «verifica finale» e «lavora fino in fondo» NON sono la causa della fase di redazione: prima delle 10:06 non sono mai scattati.
- Censimento (26 novembre): il budget della conversazione (mascheramento a 80%, piegatura in compaction.py, avviso «context at 84%» in course.py, scheda di missione) viene solo da context.budget_tokens (stack.py). Il budget nasce dall'impostazione cfg.context_window (mai passata dall'app, resta vuota) oppure dalla richiesta /v1/status; se la richiesta dà nulla vale FALLBACK_CONTEXT_TOKENS = 32768 (stack.py:67), scritto nel codice. Il 131072 del Loader e del monitor arriva all'harness solo da quella richiesta.
- Altri valori 32768 scritti nel codice: session.py:975 (window_tokens(), usata per quanto di un allegato entra nel messaggio) e il parametro di default in attachments.py:438. La chat semplice (serve/chatctx.py) legge invece direttamente engine.max_context.
- La sessione tecnica (side-context=32000 nella configurazione del motore) è un'altra finestra, voluta: serve ai riassunti della compaction e alle chiamate di supporto; 3 riassunti su 7 si sono interrotti per il limite di lunghezza (finish_reason length) due volte e sono passati all'estrazione.
- Dopo una richiesta a vuoto il budget non viene più riletto fino alla richiesta successiva (session.py:1898); l'esito nullo è silenzioso (stack.py refresh_budget).
- Rotta cloud (26 novembre, segnalazione dell'utente: la sessione «Demonology QW 4» girava su un provider cloud): LlmClient.context_window (tadamoo/llm/client.py:224) vale l'attributo context_window del provider dell'assegnazione, altrimenti chiede al motore LOCALE (non al cloud): motore non caricato = nulla = 32768. Gli attributi oggi: Z.AI vuoto, Qwen 4 Max 132044, Qwen 4 Flash 131072. Il profilo segue l'assegnazione della funzione (@primary), non la rotta davvero usata dopo il ripiego automatico «nessun modello caricato» verso un altro provider (chat_completion). Nel registro d'uso del 26 la sola chiamata executor cloud è delle 09:00:52 su Z.AI glm-5.3 (prompt 34727); non ci sono chiamate «qwen»: la rotta della sessione non è dimostrata dai dati.
- Finestra di Qwen 4 Max (dubbio dell'utente, 26 novembre): la pagina ufficiale Alibaba Cloud Model Studio per qwen4-max-preview indica 1M di contesto e 393216 token di uscita (da una ricerca in rete, pagina non aperta). Negli attributi del provider c'è 132044 (Qwen 4 Max) e 131072 (Flash): troppo bassi, il budget della conversazione sarebbe 8 volte più piccolo del vero. La preview risulta finita il 25 novembre alle 24:00 (UTC+8) e il modello potrebbe non essere più disponibile: da verificare.
- Valori fissi nella compaction (verificati 26 novembre): la chiamata di riassunto ha max_tokens = answer_tokens 1500 (side_uses.py, regolabile 200-4000), blocchi da 10000 token, lettura massima 96000 caratteri e riassunto fino a 8000 caratteri (compaction.py) senza legame con la finestra o con max_output del provider; su una rotta esterna la finestra tecnica è al massimo EXTERNAL_WINDOW = 30000 (side_uses.py:31, llm/client.py:219), sul motore locale è side-context=32000 della configurazione. Un riassunto che arriva a 8000 caratteri non sta in 1500 token: 3 riassunti su 7 si sono interrotti per lunghezza due volte e sono passati all'estrazione meccanica.
- PROVA su branch (26 novembre, richiesta dell'utente): fix/context-window-route (worktree D:/Projects/basalt-wt-ctx, commit 0f921f9c1, NON unito a master): context_window segue la rotta effettiva (ripiego compreso), il budget si rilegge ogni 30 s durante la richiesta, il limite del riassunto passa a 3000 token; test del branch verdi (tests llm e compaction, 139). Resta: tetto del peso fisso in compaction.py:416, suite completa, prova su sessione reale (in coda per quando l'utente è al PC), valori dei provider (Qwen 4 Max 1000000 e 393216; GLM-5.3 1000000 e 131072, da verificare).
- PROVE DAL VIVO (26 novembre, motore Basalt locale IQ4_XS, RTX 5090 a 600 W, server avviato dal worktree live con le correzioni): contesto 131072, sessione tecnica 32000, il harness legge 131072 (budget 109772); la sessione tecnica non fa uscire la cache della conversazione (11642 token su 11649 dopo 3 chiamate); prompt fisso contato dal server: sistema 1990 + 50 strumenti 9126 = 11116 token, i 34727 della prima chiamata reale hanno circa 23600 token di blocchi a runtime. Riassunto della compaction (stesso testo da 110k token): sessione tecnica, limite 1500: 1 troncato su 14 (poi estrazione), 3000: 0 su 14, riassunti fino a 2253 token; slot principale, limiti 131072/100000/80000/60000/40000: 0 troncati su 30, 11,7-13,8 s mediana, riassunti 712-2035 token (4 su 30 oltre 1500). Un limite grande non cambia qualità né tempi (il modello si ferma da solo a ~1000 token) ma nella sessione tecnica da 32000 token è impossibile: digest.part_chars toglie 2,5 caratteri di lettura per ogni token di limite e con 131072 spezza il testo in 72 chiamate. Script in tests/live/ del branch test/live-2026-11-26.
- UNITO in master e nella release 2.4 (26 novembre): finestra per rotta, rilettura ogni 30 s, riassunto a 3000 token. Restano: tetto del peso fisso in compaction.py:416, scheda di missione per i file creati da comandi, mostrare nel monitor quando la finestra è assunta, e il giro su un provider cloud.
- Corretto (finestra per rotta) e unito in master (release 2.4).

**Decisioni e punti aperti**

- Da decidere con l'utente: rileggere la finestra dal server anche durante la richiesta mentre il budget è quello di riserva; non compattare presto sul valore di riserva; far registrare alla scheda di missione anche i file creati da comandi; rifare i riassunti interrotti invece di passare all'estrazione.
- Per i provider cloud: impostare context_window negli attributi (Settings > Providers) è il rimedio immediato; da decidere se il budget deve seguire la rotta effettivamente usata (anche dopo il ripiego) e se un provider senza finestra dichiarata debba chiederla, non prendere quella del motore locale.
- L'utente decide i valori negli attributi dei provider (Qwen 4 Max: 1000000?); non toccati da me.
- L'utente chiede: finestra e token in uscita del provider (già nel record: context_window e max_output) usati dall'harness per budget, soglie e limiti di riassunto, anche quando si ripiega su un altro provider; e nessuna funzione di compaction con numeri fissi non informati.
- Limite di uscita del riassunto: 3000 (branch) copre il massimo visto (2253); 4000 è il massimo oggi consentito dalle impostazioni. Per usare 40k-131k serve riassumere sullo slot principale o una sessione tecnica più grande (VRAM): decisione dell'utente.

**Problemi futuri previsti e come pensiamo di risolverli**

- Rileggere la finestra durante la richiesta cambia la soglia di compattazione a metà esecuzione: va provato con una richiesta lunga vera.

### 60. Ordine dei provider trascinabile e ripiego a catena nell'ordine della lista (fatto)

Richiesta dell'utente (26 novembre): nella pagina Models > Providers i provider si possono trascinare; l'ordine è quello in cui si provano quando la rotta scelta non risponde (primo, poi secondo, poi terzo). Fatto sul branch feat/provider-order (worktree D:/Projects/basalt-wt-order, commit 155aa54e9, NON unito a master).

**Fatto e problemi risolti**

- Registro: reorder(ids) e failover_chain(funzione) in tadamoo/llm/store.py; il client prova la catena (rotta scelta, modello caricato, poi i provider nell'ordine della lista) e un errore non seguito da testo scritto manda alla rotta successiva, con le stesse regole (consenso, tetto); l'errore vero resta quello sollevato. POST /api/llm/providers/order; pagina con posizione, frecce su/giù (tocco e tastiera, 44 px) e trascinamento col mouse; test e docs/harness.md aggiornati; 139 test verdi.
- Una funzione puntata per nome a un modello su questo PC e una che non ripiega mai restano a rotta unica (comportamento di prima).
- UNITO in master e nella release 2.4 (26 novembre): ordine dei provider trascinabile e ripiego a catena. Da guardare nella pagina vera e dal telefono (trascinamento e frecce).
- Ordine dei provider trascinabile e ripiego a catena: unito in master (release 2.4).

**Decisioni e punti aperti**

- Da decidere con l'utente: il ripiego su errore dal modello locale caricato verso provider cloud è nuovo (prima solo se nulla era caricato) e fa uscire il testo dal PC per le funzioni con consenso; il consenso per funzione resta la regola. Da provare nel browser vero e sul telefono (trascinamento e frecce).

**Problemi futuri previsti e come pensiamo di risolverli**

- Non verificata a vista nella pagina vera (solo test e controllo DOM esistente); l'app in uso gira ancora da master.

### 61. Risposte lunghe a parti: soglia dal limite misurato (22k token?) contro il comportamento reale del modello (chiude a 1,5-3k) (fatto)

Verifica chiesta dall'utente (26 novembre): non esiste un limite fisso di 4000 token. Soglia 3000 token se il modello non è misurato, altrimenti 60% di length.limit_tokens; parti da ~2000 parole (~3000 token) con tetto ~7000 token (2000 x 1,6 x 2,2); il «4k» viene dal consiglio di Gemini Neon (non misurato) e dalle misure nostre: first_stop 1560 token (IQ4_XS) e 3192 (IQ3_S); studio: chiesto 10000 parole il modello chiude mediamente a 5045, 6000 a 3285, 3000 a 2073, sempre finish=stop.

**Fatto e problemi risolti**

- Il comportamento è del modello (chiude il turno da solo), non un limite di finestra o di uscita: non contraddice 1M di contesto e 131k di uscita, che sono tetti e non scelte del modello.
- Dal record misurato del motore locale (IQ4_XS): limit_tokens = max(reliable 30000, observed_max 37092) = 37092 -> soglia = 60% = 22255 token (circa 14800 parole in italiano). Il reliable_tokens somma 19-34 pezzi continuati da ~1k token e observed_max conta il ragionamento: sono molto più della risposta in un turno (first_stop 1560-3192; studio ~5000 parole). Se confermato dal server vivo, una relazione da 5000 parole (~7500 token) NON verrebbe divisa in parti.
- MISURA DAL VIVO (26 novembre, motore locale IQ4_XS, RTX 5090 a 600 W, 40 prove dirette sul server, richiesta in italiano di una relazione con introduzione, sezioni e conclusione, 5 campioni per cella, token della risposta contati sul solo testo con il tokenizer del server, ragionamento a parte): tutte finite con stop, nessuna con length. Parole scritte / chieste (mediana), ragionamento acceso: 1000 -> 1,06; 2000 -> 1,19; 4000 -> 1,17; 8000 -> 0,75 (5528-11109 parole, risposta 9017-15450 token). Ragionamento spento: 1,14; 1,06; 0,97; 0,81. Quindi fino a 4000 parole il modello scrive quanto chiesto in un solo turno; a 8000 ne scrive il 75-81%; il punto di rottura sta fra 4000 e 8000 parole (circa 6000-12000 token), non a 3000 né a 4000 token. La soglia di 3000 token (modello non misurato) divide troppo presto; quella da misura (22255 token, circa 14800 parole) troppo tardi. Mancano: 6000, 10000, 12000, 16000 parole e la via del harness (temperatura 0).
- UNITO in master e nella release 2.4 (26 novembre): soglia a 10000 token e conversione italiana 1,6. Restano da misurare il guardiano dei passaggi ripetuti (una prova da 16000 parole chiusa per lunghezza a 19894 token) e la via del harness: col prompt di sistema del harness il modello a volte risponde con una chiamata a strumenti o con un testo corto (5 prove su 12).
- FATTO (27 novembre, master 02cc8d9d0, non pushato): la capacità di una risposta (lunghezza in token dichiarata a mano per modello o provider, altrimenti misurata, altrimenti 10000, per le parole per token) dimensiona parte, minimo di una parte, massimo di parti, continuazioni, tetto di uscita del segmento, prompt del piano, pezzi del controllo e lunghezza di default. Le parole per token sono un'impostazione della conversazione (Settings > Inference, icona «i» con le fasce per lingua), 60 se vuoto; tolte dal record del modello e dal form dei provider.
- FATTO: una lunghezza data è un ordine di grandezza (0,8-1,25 volte), stretta (0,97-1,03) se la richiesta dice «esattamente»; l'evento verify porta band e within_band.
- Impostata a mano a 15000 la lunghezza del modello Qwen3.8 Flash IQ4_XS (record nei dati utente); il server già acceso la rilegge al prossimo caricamento.
- Resta fisso solo VERIFY_TOKENS = 1500 (risposta corta del controllo), non una soglia di parole. Le continuazioni sono ora 3 (erano 2).

**Decisioni e punti aperti**

- Da verificare sul server vivo (GET /v1/status, length.limit_tokens) e da decidere con l'utente: basare la soglia su first_stop_tokens e sul rapporto chiesto/scritto misurato, non su reliable_tokens e observed_max (ragionamento compreso); e non applicare la misura del motore locale a una conversazione su un provider cloud.
- Soglia per le parti: da fissare su una misura più fine (6000-16000 parole, più campioni, via harness) e basata sul rapporto scritto/chiesto, non su reliable_tokens né observed_max.

**Problemi futuri previsti e come pensiamo di risolverli**

- Soglia troppo bassa = parti inutili e più chiamate; troppo alta = il turno chiude a metà del testo.

### 62. Strumenti sui file a blocchi: mappa, sezioni, intervallo di parole e copia da una risposta senza riscriverla (fatto)

Richiesta dell'utente (27 novembre) dopo la sessione «Progetta un sistema su aws…»: per scrivere in un file la risposta appena data servivano 22 chiamate, perché nessuno strumento copia un testo già scritto e edit_file chiede di ricopiare il vecchio testo. Estesi i tre strumenti esistenti (nessuno nuovo).

**Fatto e problemi risolti**

- FATTO (master 2bc2dc5db, non pushato): read_file con outline (mappa con versione), section (per titolo) e words=[da, a] (le righe che contengono quelle parole).
- FATTO: edit_file con lines (serve la versione) o section e action replace, delete, insert_after, insert_before, move_after; il testo da text o da source. Una versione diversa è rifiutata e la risposta porta la mappa attuale.
- FATTO: write_file ed edit_file prendono source: l'ultima risposta della conversazione («last», «2») o un file, con section, lines o words per una parte; il harness copia, il modello non riscrive. Restano i controlli di write_file (metà del testo chiede overwrite), proprietari, sintassi, fine riga.
- Test: 20 nuovi in tests/test_file_pieces.py, 69 degli strumenti esistenti e 425 delle suite che toccano i tre strumenti passano; tests/test_cold_tools.py::test_the_real_stack_lists_fewer_characters_with_the_switch falliva già su master (28615 contro 36223 caratteri).

**Decisioni e punti aperti**

- Estendere i tre strumenti invece di crearne di nuovi (deciso dall'utente il 27 novembre): ogni strumento in più costa token fissi; i nuovi parametri aggiungono circa 2200 caratteri (circa 550 token) alla lista, quindi la cache del prefisso si ricalcola alla prima richiesta delle conversazioni aperte.

**Problemi futuri previsti e come pensiamo di risolverli**

- words=[da, a] torna righe intere: con paragrafi molto lunghi l'intervallo restituito è più ampio di quello chiesto.
- section e move_after presuppongono titoli Markdown; su testi senza titoli funzionano solo le righe.

### 63. Efficienza della chat di TaDaMoo: troppe richieste, memorie fuori tema, contaminazione tra sessioni (studio) (fatto)

30 novembre, studio a freddo con la sessione oracle, nessuna modifica. Causa principale della «contaminazione»: tutte le chat senza progetto condividono la stessa cartella di lavoro, e da lì vengono il database delle note, la cartella degli artifacts e l'audit. Il costo più grosso: il libro intero resta nella storia e ogni passo rimanda circa 340.000 token.

**Fatto e problemi risolti**

- La risposta in un colpo solo era di 13.489 parole (il modello satura attorno ai 13-16k token a risposta) contro le 30.854 del file costruito a pezzi, che il modello ha salvato come backup in chat-workspace/.tadamoo/artifacts/codice_delle_ceneri_30k.md prima di sovrascrivere il file.
- Risolto il caso con gli strumenti a blocchi (task 62): write_file(path, source={message: last}) è una sola chiamata.
- Sessione del libro, fatti verificati nei dati: alle 22:13:07 il PRIMO messaggio ha avviato da solo la scrittura a parti (34 parti, 200.000 parole) anche se l'utente aveva chiesto di fargli prima domande, fare ricerca e piano e partire solo al suo via; in 4 ore e 9 minuti 94 parti, 6 riprogrammazioni, 165.419 parole, poi una revisione di 2 ore e 20 minuti con 583 chiamate (289 correzioni applicate, 114 no).
- Perché i capitoli in fondo sono magri: quando una parte esce sotto il target, il programma riduce il target di tutte le parti rimaste (da 5926 a 1194 parole) e non lo rialza mai; la richiesta di ogni parte ripete l'intero compito del capitolo («Scrivi il Capitolo 13… 5926 parole per lingua») e le parti di continuazione senza titolo («untitled») fanno ricominciare il capitolo: da qui i capitoli duplicati (18, 19, 22, 23).
- L'inglese non è stato scritto: il compito di ogni parte chiedeva due file, ma il motore produce un solo testo. Il file ha preso il nome dal primo titolo (`capitolo_1_introduzione…`), non quello chiesto.
- Fatti verificati da oracle (file e righe): le note di progetto di tutte le chat stanno nello stesso database (`tadamoo/memory.py:69`, `serve/handler.py:4550`): 33 note, tra cui Rasputin, ER100, telegiornale, PSLLMKit; escono a ogni messaggio (`session.py:830`, `stack.py:496`) e si accumulano nella storia.
- I piani di tutte le conversazioni vanno in testa a ogni conversazione (`plans_summary`, `session.py:745`); le note di progetto sono marcate non fidate e pesano sulla Rule of Two.
- Perché «stato??» porta PSLLMKit ed ER100: una richiesta di una o tre parole fa passare ogni nota che le contiene, anche sotto la soglia (`memory.py:238-257`, regola «few and covers»); il filtro `memory_rank` non è partito perché la sessione tecnica non c'era (`side.py:52`).
- Memorie personali: parole tagliate alle prime 5 lettere («passa» = «passaggi», «files» dentro «Program Files»); su richieste lunghe bastano 2 parole in comune e ne escono 13, quasi tutte supposizioni (guess).
- L'agente ha letto da solo la cronologia del telegiornale con un comando di shell (messaggi 49-57): il sistema non l'ha iniettata. L'audit è per cartella di lavoro e non porta l'id della sessione.
- Chiamate: fase libro 714 chiamate e 38,8 milioni di token di prompt (36,8 in cache); dopo il libro 36 chiamate per 3 domande brevi, ognuna con 336-360 mila token di prompt, perché il libro (1,13 milioni di caratteri) resta come messaggio dell'assistente e la compattazione parte solo dall'80% di una finestra di 891.808.
- Le 583 chiamate del longform: circa 102 per le parti, circa 95 per la verifica a pezzi piccoli (dopo i replan `part_max` è sceso a 1100-1200 parole), circa 385 per le correzioni una per una (289 applicate, 114 no).
- Avvio automatico: `detect_long_request` (`longform.py:280-302`) guarda solo il numero di parole e un verbo di scrittura; la deroga «prima lavora/ricerca» esiste solo sul percorso esplicito (`session.py:1588`), non su quello automatico (`1601-1604`).
- Verificato il 2 dicembre: lo studio è chiuso; le correzioni sono il piano 103, applicato il 30 novembre.

**Decisioni e punti aperti**

- Da decidere con l'utente: fare il fold a risposta finita (contesto sopra soglia) invece che alla richiesta successiva, per non far cadere due minuti di compattazione sull'attesa.
- Da decidere con l'utente: salvare in automatico come file, con il link, ogni risposta finale molto lunga.
- Nessun limite al ragionamento per passaggio (regola dell'utente): si riduce con meno passaggi.
- Nessuna modifica per ora: solo studio (ordine dell'utente, 30 novembre).
- Piano di correzione scritto con oracle: vedi il task 103.

**Problemi futuri previsti e come pensiamo di risolverli**

- Il server in uso partiva da prima del merge dei task 56, 57, 59: probabile che quella sessione ne fosse senza (non verificato).
- Il ragionamento dell'agente non è salvato nella cronologia: per il ragionamento serve la registrazione del server.
- Non verificato: il contenuto delle memorie personali (file cifrato), l'attribuzione di ogni riga del registro dei consumi a una sessione, le chiamate al motore locale, il codice degli slot di Basalt (qui la sessione girava su Qwen esterno).
- Probabile ma non provato: i capitoli duplicati nascono dalle parti di continuazione senza titolo, che ricevono l'intera istruzione della sezione (`resplit`, `longform.py:849-891`).

### 64. Capacità di una risposta = una sola inferenza: la vecchia misura è ritirata e resta solo il numero dichiarato (fatto)

Decisione dell'utente (27 novembre): la capacità di lunghezza è quanto una singola chiamata al modello scrive (solo risposta, senza pensiero); il harness può concatenare chiamate senza fine, quindi un prompt non ha capacità. La misura per continuazioni (testo senza fine, «vai avanti» fino a 30.000 token) misurava un'altra cosa ed è considerata inaffidabile: nessun dato che ne deriva è usabile.

**Fatto e problemi risolti**

- FATTO in master (c711d236a, f820d58db; non pushati, NON nella release 2.5 pubblicata): limit_tokens() legge solo il numero scritto a mano (altrimenti vale il generale, 10.000 token); tolti la misura, l'opzione --measure-length, i bottoni del Loader, l'azione API e l'aggiornamento dall'uso (somma pensiero e risposta).
- FATTO: i numeri misurati restano nel file del record ma in memoria hanno una trappola (Tripwire): ogni lettura scrive chi l'ha chiamata in lengths/tripwire.log e solleva TripwireError. Il riassunto di /v1/status e il Loader mostrano solo il limite e da dove viene.
- FATTO (f2d250fdc): tolto il tetto sul prompt (200.000 parole) e il massimo di parti che ne derivava; resta il minimo di 50 parole.
- FATTO (065949338): tolti RETRY_TOKENS (8192 raddoppiato fino a 131072) e DEFAULT_MAX_TOKENS (4096); una chiamata di strumento tagliata si ripete una volta senza limite nostro; le API che vogliono max_tokens usano Max output del provider, poi Reply length, poi il generale.
- In master e pubblicato nelle release.

**Decisioni e punti aperti**

- Da fare, quando l'utente è al PC e dopo aver progettato un metodo con revisione: la misura nuova, di una sola chiamata con una lunghezza chiesta, senza continuazioni, solo risposta. Nessuna misura nel frattempo: vale il numero dichiarato.
- Task futuro (27 novembre, deciso dall'utente): rifare la misura della capacità con un metodo scientifico (una sola chiamata, lunghezza chiesta, solo risposta, con revisione del metodo e dell'esecuzione); per ora vale solo il numero dichiarato.

**Problemi futuri previsti e come pensiamo di risolverli**

- La release 2.5 pubblicata (nuspy/tadamoo) contiene ancora la vecchia misura, il tetto sul prompt, RETRY_TOKENS e il 4096: il codice nuovo è solo in master.

### 65. Numeri del harness che non derivavano dalla capacità o che l'utente non aveva deciso: tolti o adeguati (fatto)

L'utente (27 novembre) non conosceva questi numeri e chiede che si basino solo sulla capacità di risposta o che spariscano. Trovati nel codice, tutti scelti da sessioni di Claude precedenti senza una sua decisione registrata.

**Fatto e problemi risolti**

- FATTO (27 novembre, master 90547f99a e da9aad2cf, non pushati): i tre testi che il modello legge dicono una sola chiamata a write_long per un testo intero, qualunque sia la lunghezza: il harness lo divide.
- FATTO: tolto il «quarto» della capacità (minimo di parte, piano da 4 a 13 parti, continuazioni derivate): un testo ha esattamente le parti che gli servono quando una parte tiene quanto una risposta (totale / capacità, arrotondato per eccesso); un piano con un altro numero di parti si chiede una volta in più e poi si usano parti uguali.
- FATTO: il controllo del testo scritto a parti si fa una volta sola e ogni correzione trovata viene applicata (via i 2 giri, le 10 correzioni per giro e le 6 per lettura).
- FATTO: nessun tetto di uscita nostro su una parte, un piano, una stima, un controllo o una correzione; una parte tagliata dal server si fa proseguire finché finisce, e una continuazione che non aggiunge nulla o ripete l'ultimo pezzo la ferma.
- FATTO: la soglia della risposta finale molto lunga salvata come file è la capacità in parole.

**Decisioni e punti aperti**

- Deciso dall'utente: MAX_CONTINUATIONS = 2 dell'agente resta; il tooltip delle lingue resta com'è (i valori di Claude); la release 2.5 non conta, si rifarà.
- Da fare dopo: la strada «in un colpo solo» ha ancora chiamate tecniche attorno alla risposta (smistamento della richiesta, controllo «lavora finché è fatto», revisione dopo il lavoro con strumenti, suggerimenti, compattazione); da esaminare quali tenere.

### 66. Prove dal vivo con il modello Q4: funziona, ma i testi lunghi escono più corti del chiesto (fatto)

27 novembre notte, dalla GUI vera con Qwen3.8 Flash IQ4_XS e capacità dichiarata 15.000 token. Il percorso nuovo regge; la lunghezza dei testi a parti no: 66–82% di quanto chiesto contro la fascia 80–125%.

**Fatto e problemi risolti**

- FATTO: nessuna misura vecchia letta (tripwire.log assente, status con solo il numero dichiarato); richiesta di 14.000 parole senza scheda e con la nota del harness; risposta lunga salvata come file con link e suggerimento «continua»; strumenti sui file a blocchi (mappa e sostituzione di una sezione, altri capitoli identici); mascheratura dei vecchi risultati.
- FATTO (in master, non pushati): corretti il testo sulle parole oltre cui si usa write_long (6cf91bce1), il risultato di write_long (30d3c75e1), la sostituzione di sezione che toglieva l'intestazione (7050b4f3e), le parole mancanti di una parte corta che non passavano alle parti dopo (1585d0af9).
- 1 dicembre, misurato con il provider primario in uso (Qwen 4 Max in abbonamento): 6000 parole chieste, 6474 scritte (108%, dentro la fascia 80–125%), in una chiamata di `write_long`, controllo e correzione di tre refusi. 219 test della scrittura a parti passano.

**Decisioni e punti aperti**

- Da discutere (rimandato dall'utente, di notte): come far arrivare i testi lunghi alla lunghezza chiesta. Strade: (1) seconda passata sulle sezioni corte con parole contate; (2) chiedere di più alle parti dopo, euristica da un solo campione; (3) parti molto più piccole, una sezione per chiamata; (4) lasciare il suggerimento «continua». Consiglio: prima la misura scientifica (500/1.000/2.000/4.000/8.000 parole, 3 ripetizioni, parole contate, 15–20 minuti di GPU), poi la 1 o la 3.
- Ipotesi dell'utente da mettere alla prova (27 novembre): forse è proprio il target di lunghezza dichiarato a far scrivere meno. Dai dati già salvati: la lunghezza segue il target (una parte da 10.000 chieste: 8.241 parole; due da 5.000: 7.729 in tutto; quattro da 2.500: 6.934 in tutto), quindi il numero comanda, ma con uno scarto stabile del 70–80%. Due meccanismi possibili, non verificati: il modello si ferma quando crede di aver raggiunto il numero e conta le parole peggio dei token (in italiano una parola vale più token); il numero fa chiudere il testo prima di quanto farebbe da solo. Le cinque prove non separano le cause (cambiano insieme richiesta, numero di parti e lunghezza). Bracci da aggiungere alla misura scientifica (idea dell'utente: il modello non sa contare le parole, sa però il livello di dettaglio), tutti sullo stesso argomento, 3 ripetizioni, parole contate dopo: (A) nessun riferimento alla lunghezza, per vedere la lunghezza naturale; (B) il numero di parole chiesto (500, 1.000, 2.000, 4.000, 8.000); (C) il numero gonfiato di 1,5 volte; (D) formulazioni qualitative che non dicono la lunghezza, ognuna provata a parte, in due famiglie. D1, completezza e precisione: «il più completo possibile», «il più dettagliato possibile», «con il massimo livello di precisione», «con descrizioni ampie ed esaurienti», «il più lungo possibile». D2, profondità e ampiezza (aggiunta dall'utente il 27 novembre): quanto deve essere approfondita la risposta, quanto dettagliata, quanto estesa nelle cose che analizza e nelle loro conseguenze, quanto bene deve descrivere ogni cosa. Scopo: vedere che capacità reali ha il modello con questi segnali e, da lì, decidere come cambiare i prompt e il comportamento del harness quando una chiamata deve produrre molti token. Da verificare se la formulazione dà più dettaglio ma non una lunghezza prevedibile; il conteggio resta a posteriori, fatto dal harness. Proposta mia non ancora accettata: braccio E, lunghezza guidata dalla struttura (per esempio 12 sezioni da 4 paragrafi).
- Da tenere presente: gli altri modelli locali e i provider nel cloud si comportano in modo diverso; nessun numero nel codice per un solo modello.
- Accettate le prove A, B, C, D1, D2; «accetto» letto anche per la E (struttura guidata), da correggere se non era così. Non partono con la GPU occupata e prima di lanciarle avviso.

**Problemi futuri previsti e come pensiamo di risolverli**

- Strano da capire: chiamate singole da 14.746, 15.623 e 12.421 token, ma parti da 3.000–8.000; forse il conteggio d'uscita include il pensiero (non verificato); le prove a più parti vanno peggio di quella a parte sola (ipotesi).
- Il «55–70% per parte» è una stima dai token × 0,6, non parole contate: non è una misura.
- Il controllo «lavora finché è fatto» ha respinto due volte una risposta giusta (causa non verificata); due chiamate laterali da 4–6 minuti prima di una richiesta (non indagato).
- 1 dicembre: i 219 test della scrittura a parti passano; la misura sul modello vero non è stata fatta: il modello è scaricato e sul PC c'è una build di gioco aperta, quindi non l'ho caricato. Aspetta il tuo via.
- Il modello locale Q4 non è stato misurato: con un primario cloud la richiesta non lo carica (come deciso) e cambiare il primario è una tua impostazione.

### 67. Perché una chiamata scrive ~15.000 token e un'altra 2.000–3.000: analisi a freddo, cause probabili e cosa manca (fatto)

Analisi senza GPU dai log del 27 novembre e dal codice. Le chiamate grandi sono riscritture di una bozza nel prompt o giri dell'agente pieni di pensiero; le parti da zero finiscono da sole dopo 3.300–4.900 parole.

**Fatto e problemi risolti**

- FATTO: classificate le chiamate grandi (14.746 e 12.421 = riscrittura di una bozza di 7.000–7.700 parole; 15.623 = pensiero dell'agente, parte visibile ~1.500 token).
- FATTO (nel codice): le parti non hanno pensiero, nessun tetto nostro, stanno nello slot principale e non ricevono end_turn_bias; la sessione tecnica non è sul loro percorso.
- FATTO: lo studio vecchio (docs/harness-study/long-answers.md) dava già il 50% senza sessione tecnica: oggi 55–70% con la sessione tecnica accesa e IQ4_XS.
- FATTO (accettato dall'utente): ogni parte è salvata nell'audit del Chat (`long_part`: richiesta, parole chieste e scritte, motivo di fine, chiamate, token) e il ricalcolo come `long_replan`; vale da ora in poi.

**Decisioni e punti aperti**

- Da fare con la GPU, dopo il tuo OK: la misura scientifica (parole scritte in funzione di parole chieste) e, se vuoi la prova diretta, la stessa con --side-slot 0 per escludere la sessione tecnica.
- Cambia il giudizio sulle strade: la seconda passata che amplia le sezioni corte darebbe solo +6% (la riscrittura segue la lunghezza del sorgente); le parti piccole (richiesta sotto 3.500–4.500 parole) sono rispettate.

**Problemi futuri previsti e come pensiamo di risolverli**

- Il ricalcolo dopo una parte corta fa avvitare le parti (5.647 → 3.089 → 3.085 token): difetto del harness, non ancora corretto.
- L'ultima parte esce sempre corta (~45% in due prove su due): le si dice di chiudere il testo.
- Tutte le parole per parte sono stime (token × 0,59), non conteggi; la differenza tra «tetto per turno» e «sotto-consegna proporzionale» non è distinguibile con questi dati.

### 74. Un'API di LTX Studio fatta per il videonews, con lavoro a lotti (fatto)

28 novembre. Richiesta a LTX Studio: una richiesta con molti lavori (immagini, B-roll, take parlanti), ordinati per modello, senza ricaricare i modelli tra uno e l'altro.

**Fatto e problemi risolti**

- FATTO: richiesta inviata a `ltxstudio-37` con il modello di riferimento delle nostre sessioni residenti (`tadamoo/media/client.py` Session, `worker.py --session`, `ltx_launch.py --resident`).
- FATTO da LTX Studio (senza GPU, 28 novembre): API a lotti scritta e provata con 21 test; il nostro esempio passa il piano a secco con i nomi corretti (num_frames, ltx_release, image_path, video_path, engine); stato su disco, ripresa, annullamento, classe d'errore. Non ancora in master né provata dal vivo.
- API a lotti scritta e provata senza GPU (28 novembre); usata dalla scena di prova e dalla prova generale del 29-30 novembre.

**Decisioni e punti aperti**

- La forma dell'API la sceglie LTX Studio; arriva dopo il suo piano. Vale per le modalità B (skill) e C (API) del task 68.
- Forma proposta da LTX Studio: POST /batch con lavori (id, kind, params, after, '@out:ID'), ordine automatico (tipo, architettura, release, checkpoint, LoRA, risoluzione), GET /batch/{id}, /plan con dry_run, un solo lotto alla volta. Esempio di dieci lavori: D:\tmp\generator_test\batch_example.json.
- Fatto da sapere (dichiarato da LTX Studio): oggi l'API lancia un processo nuovo per ogni video e non tiene il modello caldo; la GUI usa un server residente (:8190). Far passare i video dell'API da lì è la parte che vale di più.
- Parere: il modello caldo conta più del lotto (circa 10 minuti a telegiornale di avvii a freddo); mancano ripresa dopo errore con stato su disco, errori per lavoro con classe leggibile da programma, annullamento di un lavoro solo, piano a secco con le misure arrotondate. Minimo utile: video dell'API sul server residente, ordinamento per gruppo, stato su disco con rinvio.

### 75. Analisi del cache MoE di llama.cpp e confronto con il livello esperti di Basalt (fatto)

28 novembre. L'utente ha chiesto di leggere il codice nuovo di llama.cpp e confrontarlo con Basalt per ricavare lezioni.

**Fatto e problemi risolti**

- Letti il diff della PR #29887, la versione attuale di `llama-moe-cache.cpp` e le PR successive; confronto con `tiers.cpp`, `expert_dispatch.cpp`, `expert_tier.cpp` e `adaptive.md`. Risultato in `D:	mp\llama_study\confronto_moe_cache.md`. Nulla eseguito.

**Decisioni e punti aperti**

- Nessuna modifica a Basalt: le lezioni (traccia dell'instradamento con simulatore, conta dei punti di tempo) sono da proporre all'utente e da provare solo se lo chiede.

**Problemi futuri previsti e come pensiamo di risolverli**

- Sono letture di codice e di descrizioni di PR dell'autore: i guadagni di llama.cpp (+6%, 2,2×) non sono stati riprodotti da nessuno qui.

### 76. Esperimento: memoria in token dei conteggi del livello esperti (confronto prima e dopo) (fatto)

28 novembre. Ramo provvisorio `exp/adapt-half-life` con l'opzione `--adapt-half-life`; il confronto breve aspetta il via dell'utente e la GPU libera.

**Fatto e problemi risolti**

- Modifica scritta e compilata sul ramo provvisorio (commit 08499f99f), test unitario passato, spenta per impostazione predefinita.
- Confronto fatto (tre corse, RTX 5090 a 600 W): nessun miglioramento coerente; struct circa +5 per cento, prose circa -5 / -7 per cento, conv alla pari. Dati in `D:\tmp\halflife_test`.
- 3 dicembre: non adottato; su tuo via libera cancellati il worktree e il ramo exp/adapt-half-life.

**Decisioni e punti aperti**

- Il ramo si può cancellare in un attimo (worktree su D:). Il confronto: tre corse brevi (spento, half-life 128, `adapt-decay 0.97` come controllo).
- Proposta: non adottare. Il ramo si cancella solo se l'utente lo decide.

**Problemi futuri previsti e come pensiamo di risolverli**

- Le soglie dei conteggi sono tarate sulla memoria corta: con memoria lunga il risultato può migliorare o peggiorare. Una corsa per braccio non distingue differenze piccole dal rumore.

### 77. App Android: accendere, sospendere e spegnere il PC dal Raspberry (fatto)

28 novembre. Voce in Impostazioni che parla solo con il Raspberry, offerta di accensione quando il server del PC non risponde.

**Fatto e problemi risolti**

- Schermata e client (`pc_power_screen.dart`, `pc_power.dart`), indirizzo del Raspberry nelle impostazioni, offerta all'avvio e al ritorno in primo piano, attesa del PC e poi del server, 11 test nuovi, suite intera passata. Commit 932b5d345.
- Stato completo del PC nella pagina (commit 995f39c66); attesa con lo stato breve. Prova di accensione da PC spento fallita: dai log, il PC era stato fermato in modo brusco e la scheda di rete non ha svegliato il PC; ipotesi (non verificata): serve un arresto pulito di Windows, oppure l'opzione del BIOS.

**Decisioni e punti aperti**

- Solo le quattro funzioni che la skill dice esistere; sospendi e spegni con conferma.

**Problemi futuri previsti e come pensiamo di risolverli**

- Non provato su telefono vero né con il PC spento; la skill dice che `/wake` a PC spento, `/sleep` e `/off` non sono ancora provati; l'APK non è stato ricostruito.
- Accensione da spento non ancora riuscita: prova da rifare dopo un arresto pulito; se fallisce, BIOS (Power On By PCI-E, ErP). L'APK con lo stato completo non è stato ricompilato.

### 79. Riprese sempre in movimento: camera mai ferma più di 2-3 secondi (fatto)

29 novembre. La camera virtuale non ha più pause: ogni mossa cambia l'immagine almeno di una soglia; l'interlude ha spinta e roll lenti.

**Fatto e problemi risolti**

- `camera.py`: tolto hold, aggiunti `MIN_ACTIVITY`, `lively` e `keyframed(alt=)`; `shots.py`: `wide_glide` al posto di `wide_hold`; `interlude.moving`; 110 test passati; copie in Videonews allineate.

**Decisioni e punti aperti**

- Il prompt al modello non cambia; il quadro in alto a destra del riempimento non è toccato.

**Problemi futuri previsti e come pensiamo di risolverli**

- Non visto su un video vero: ampiezza di spinta e roll da giudicare dall'utente. I file di tadamoo/newscast non sono nel repository di Basalt.

### 84. Profili di inferenza completi per ogni componente (fatto)

30 novembre. Ogni componente (conversazione, piano, skill, archivio RAG) salva solo il riferimento a un profilo completo e le sue differenze; il profilo si legge dal vivo a ogni chiamata. Fasi F0–F6 scritte, F7 (prova sull'app vera) in coda.

**Fatto e problemi risolti**

- F0: ID stabili e versione per ogni preset, Machine Default fisso (non rinominabile, cancellarlo rimette i valori del programma), risolutore unico `serve/inference_profiles.py`, sette livelli di ragionamento unificati ovunque, mappatura al livello più vicino (a parità il più alto).
- F1: le conversazioni salvano riferimento più differenze; migrazione dei record esistenti al prossimo avvio; salvare un profilo avvisa i processi in esecuzione.
- F2: i piani salvano riferimento più differenze; la conversazione che esegue un piano lo segue dal vivo; il livello per passo resta sopra a tutto.
- F3: livelli per provider (elenco dichiarabile) e «salvato / usato / disponibili» nella risposta.
- F4: i comandi lanciati da una conversazione ricevono il profilo intero (`TADAMOO_INFERENCE`) e lo rileggono a ogni chiamata; il telegiornale non usa più `TADAMOO_EFFORT`.
- F5: council, documenti, immagini e riscrittura lunga ereditano dal chiamante; skill e piani si scrivono al livello massimo; l'esecuzione di una skill segue il suo profilo; ogni archivio RAG ha due profili (costruzione e uso).
- F6: API unica `/api/inference/component/TIPO/ID`; pannello web con le differenze in rosso, etichetta e ritorno al profilo; schermata nativa Android per la conversazione aperta.
- Test: 21 sui profili, 36 su conversazioni e piani, prova nel browser vero del pannello passata, test Flutter passati.
- 1 dicembre: la migrazione dei dati veri è già avvenuta sul servizio acceso (24 conversazioni su 24 con il riferimento al profilo, i profili si caricano). Resta la prova a vista del pannello sull'app installata (coda diurna); il profilo d'uso del RAG resta salvato e non applicato, per scelta.

**Decisioni e punti aperti**

- Nessun avviso sull'impatto quando si cambia un profilo; propaga dal vivo.
- Non impostato e impostato a vuoto sono distinti (`null` esplicito).
- Tutti i profili sono completi; il Machine Default è un profilo vero.
- A parità di distanza tra due livelli si va al più alto; il livello salvato non cambia mai, si mappa solo alla chiamata.
- La scrittura di skill e piani è sempre al livello massimo, non configurabile; l'esecuzione di una skill parte dal Machine Default.
- Il RAG ha due profili per archivio (costruzione e uso); l'espansione delle domande resta un uso tecnico.
- La Chat solo modello non salva niente; documenti e immagini non hanno un profilo loro.
- Su Android le due icone restano separate.

**Problemi futuri previsti e come pensiamo di risolverli**

- La migrazione dei dati veri avviene al prossimo avvio del servizio e non è stata provata su dati veri: copia di `agent_sessions.json`, dei piani e di `presets.json` prima.
- Il profilo d'uso del RAG è salvato ma nessuna chiamata lo applica ancora (l'espansione delle domande resta un uso tecnico).
- Non provato sull'app installata né sul telefono (coda diurna).

### 85. Mod compatibili con quelli di Claude Code (fatto)

30 novembre. Mod compatibili con quelli di Claude Code: host Node con esbuild, agganciati alle conversazioni, accesi per programma, conversazione, piano e skill, con un tab Mod in Connectors. Fasi C1–C8 scritte e provate; la prova sull'app vera è in coda.

**Fatto e problemi risolti**

- Studio e ricerca con la sessione `oracle`: architettura scelta (un host Node per conversazione), catena `on/next/.catch`, scambio JSON rientrante con Python.
- C1: host in `tadamoo/mods/`; esbuild 0.28.2 scaricato con il tuo permesso in `addons/esbuild` (MIT, integrità verificata); ogni mod impacchettato in un file (TypeScript, JSX, `./x.js` per `x.ts`); tutti e 7 i mod ufficiali si caricano.
- C2: ponte nel ciclo dell'agente: `tool.call` (rifiuto, riscrittura validata di nuovo, risposta del mod), `tool.check`, `prompt.submit` (riscrittura, contesto, rifiuto), `prompt.compose`, sessione e turni, comandi slash registrati dai mod; strumenti con i nomi di Claude Code (PowerShell, Read, Write, Edit).
- C3: chiamate su `$` con le regole degli strumenti: file nel workspace e nella cartella del mod, scrittura e comandi e pagine dai suoi strumenti con i permessi, archivio proprio del mod, stato, orologio e timer, modello con il profilo della conversazione, informazioni della conversazione.
- C4: pannelli e riga sopra il prompt come alberi di elementi disegnati dalla pagina web e dall'app Android (Flutter), stato e avvisi, bottoni che rispondono al mod.
- C5: acceso per programma, conversazione, piano e skill (ognuno salva solo le differenze); la conversazione di un piano lo segue; una skill applica i suoi mod mentre gira.
- C6: tab Mod in Connectors: elenco con interruttore, installazione da cartella o da GitHub (marketplace), «quanto gira qui» per ogni mod, Togli, avviso di aggiornamenti.
- C7: «Crea un mod» dalla Chat (`make_mod`, `turn_on_mod`): il modello scrive al livello massimo, il mod si costruisce e si carica una volta per controllo, resta spento finché non lo accendi.
- C8: controllo automatico una volta al giorno dell'API di Claude Code e dei mod installati; autocontrollo `python -m tadamoo.mods selftest` (51 su 51) e test che nessuna capacità dichiarata resti senza prova.
- Test nuovi: circa 70 (host, ponte, sessione, chiamate, disegno, registro, installazione, rotte sul server vero, «Crea un mod», autocontrollo) più i test Flutter.
- 1 dicembre: `skill.start`, `skill.end` e `plan.start` arrivano ai mod della conversazione (contratto del programma); autocontrollo 55 su 55, 191 test di mod e sessione.

**Decisioni e punti aperti**

- Compatibili, non «stesso concetto»: bridge/adattatore con runtime JavaScript e aggiornamenti regolari alle versioni nuove (controllo automatico che avvisa).
- Compatibilità a gradi: ogni capacità implementata è fedele al 100%, un mod che ne usa una mancante è «parzialmente compatibile» con l'elenco.
- Versione di riferimento: la più recente del repository di Claude Code. Un Node per ogni conversazione con mod attivi.
- Sui comandi di shell i mod vedono PowerShell (Windows); le modifiche a blocco di `edit_file` si mostrano sempre come «Edit».
- Contratto proprio `tadamoo` per gli eventi dei piani e delle skill; niente kit di test di Claude Code ma un piccolo mod di prova.
- Si accendono globalmente, per conversazione, per piano e per skill; anche la Chat solo modello (solo interfaccia e prompt).
- Un mod può riscrivere gli argomenti dopo Rule of Two; una domanda senza nessuno davanti aspetta nella lista delle cose in sospeso; la scrittura di un mod è al livello più alto e le sue chiamate al modello usano il profilo del componente ospite; su Android anche HTML in WebView.
- Licenza: l'utente ha verificato che la riscrittura clean-room è consentita; per ora uso di laboratorio e studio, nessun parere legale richiesto.
- 1 dicembre: chiuso. Gli eventi e le chiamate che mancano (`prompt.context`, `session.identity`, `vcs.*`, `telemetry.*`, `agent.*`, `tool.register`, ...) descrivono parti interne di Claude Code (i blocchi del suo prompt, i file di istruzioni, l'isolamento del VCS) che in TaDaMoo non hanno un equivalente: rispondere sarebbe una compatibilità finta, e il rapporto `compat` dice già «parziale» per i mod che li usano. Si fanno uno per uno se un mod vero li chiede.

**Problemi futuri previsti e come pensiamo di risolverli**

- L'API dei mod di Claude Code è «early access» e cambia tra le versioni (+32 nomi in due versioni vicine): serve tenere il rapporto di compatibilità e l'avviso.
- Il corpus di mod di terzi oggi è quasi vuoto: i soli pubblici sono i 7 di Anthropic, e nessuno gira per intero qui (rapporto: `python -m tadamoo.mods report CARTELLA`).
- Il contesto isolato di Node non è un muro: la rete non è chiusa; file, processi e pagine dei mod passano da Python con le regole degli strumenti.
- Mancano gli eventi dei piani e delle skill (contratto `tadamoo`), i mod nella Chat solo modello, gli hook classici, l'HTML libero in WebView su Android e vari eventi e chiamate (elenco in `docs/mods/README.md`).
- Non provato sull'app installata, sul telefono e con una GPU: tutto è in coda diurna.
- Restano non risposti: `plan.*` diversi da `plan.start`, i mod nella Chat solo modello, gli hook classici, l'HTML libero in WebView su Android, `tool.register`, `agent.*`, `prompt.context`, `telemetry.*`, `env.set`, `vcs.*`, `process.spawn` e il resto dell'elenco in `docs/mods/README.md`; la prova C9 sull'app vera.

### 86. Prossimi passi come righe, schermata Android, finestra del terminale (fatto)

30 novembre. Tre correzioni: i prossimi passi dopo un compito sono righe semplici (non più una scheda con domanda); l'icona «Impostazioni di inferenza» di Android apre una schermata nativa invece della pagina web; `Avvia-TaDaMoo.ps1` chiude da solo la finestra del terminale.

**Fatto e problemi risolti**

- Righe dei prossimi passi (voci aperte, controlli falliti, strumenti andati male, controlli del progetto una volta per progetto, ripasso delle modifiche) sulla pagina web e su Android; la scheda con domanda del controllo progetto è stata tolta insieme al codice che la gestiva.
- Android: la schermata nativa delle impostazioni di inferenza mostra il profilo e i dieci parametri, con le differenze in rosso e il ritorno al profilo; il test Flutter passa.
- `Avvia-TaDaMoo.ps1` in modalità app esce subito dopo aver lanciato l'app: la finestra si chiude da sola.

**Decisioni e punti aperti**

- Le domande vere dell'agente restano schede (`ask_user`, già come in Claude Code); le due icone di Android restano separate.

**Problemi futuri previsti e come pensiamo di risolverli**

- Non provati sull'app installata e sul telefono (coda diurna); la chiusura della finestra è da provare con un avvio vero.

### 87. Release 2.1, 2.2, 2.3 e 2.4 «victory-lap» pubblicate (24-26 novembre) (fatto)

Quattro uscite su `nuspy/tadamoo`: Windows (setup 704-728 MB), solo-GUI, Android, Linux completo e server Linux, ciascuna con note e checksum controllati dopo il caricamento.

**Fatto e problemi risolti**

- 2.1 (24 novembre, 3e2f22d0): motore, setup, solo-GUI, APK; README inglese e italiano.
- 2.2 (25 novembre, aeec0da48): cinque release con l'importazione dall'originale.
- 2.3 (26 novembre, 4ed68be3a): ricongiunto tutto, cancellate le vecchie.
- 2.4 (26 novembre, c620975e5): finestra per rotta, ordine dei provider, soglia a 10k, correzione dell'APK, script di prova dal vivo.

**Problemi futuri previsti e come pensiamo di risolverli**

- Dalla 2.4 in poi tutto il lavoro del 27-30 novembre non è in una release né in un commit.

### 88. Correzioni dopo l'importazione dall'originale (25 novembre) (fatto)

Avvio impossibile («merge 0 names…»), `model_config() … 'vision'`, dettatura rotta, e il controllo statico di tutte le chiamate contro le firme vere.

**Fatto e problemi risolti**

- Avvio: il modello Uncensored ha gli a-capo Windows nella sezione dei merge del tokenizer; il server nuovo li leggeva male: corretto.
- Il «Load» del Loader chiamava `model_config` con la vecchia firma (commit cb4b5cf76), con due test.
- Dettatura: `voice.json` era ridotto a 558 byte, ripristinato dalla copia con i valori di oggi.
- 23.563 chiamate controllate: una sola davvero rotta (quella del Loader); una chiamata dei piani cade in silenzio su una lista vuota (`create_standard_tool_registry()` senza argomenti in `plan_skill_fill`).

**Problemi futuri previsti e come pensiamo di risolverli**

- La chiamata dei piani in `plan_skill_fill` va ancora sistemata a parte.

### 89. Regola dopo l'incidente del setaccio (25 novembre) e blocchi del PC (24 novembre) (fatto)

Il setaccio automatico ha chiuso TaDaMoo e la sessione dell'utente: nessuno script mio ferma app o sessioni da solo. I blocchi 0x50 vengono dal registro di Windows.

**Fatto e problemi risolti**

- Incidente 25 novembre 21:56: il controllo di inattività non vedeva la sessione aperta con un messaggio in coda; app rimessa alle 22:04.
- Dump dei blocchi: il kernel sbaglia in `CmpCheckRegistry2` caricando un file del registro per `CompatTelRunner.exe`; non è la GPU né i driver.

**Problemi futuri previsti e come pensiamo di risolverli**

- Da fare da te: `sfc /scannow` e `DISM /RestoreHealth`.

### 90. Telegiornale: lotto di 100 immagini, test visivi, testo ungherese col piano, scena di prova (28-29 novembre) (fatto)

Con la sessione di LTX Studio: 100 immagini per scegliere i generatori, test cieco, testo ungherese scritto da TaDaMoo con il piano, scena di prova in K1 con profili dei parlati definitivi e regola dei 10 secondi.

**Fatto e problemi risolti**

- Lotto delle 100 immagini finito prima della stima e pagina di revisione a pixel reali.
- Il testo ungherese è stato prodotto da TaDaMoo con il piano; lettura del testo fatta da me.
- Profili dei parlati definitivi: K1 senza negativo, Detailer sul clip intero; nessun clip oltre 10 secondi; scena di prova consegnata e montata (limite: cambio di angolo).
- Tempi corretti dopo la correzione di LTX Studio.

**Decisioni e punti aperti**

- Ricetta, LoRA e parametri dei video non riguardano TaDaMoo: li decidono LTX Studio e l'utente.

### 92. Correzioni del 30 novembre su inferenza e telegiornale (fatte) (fatto)

Sessione tecnica sempre senza ragionamento e fuori dalla skill; il livello chiesto dal chiamante arriva davvero al provider; tolti i tetti di risposta; tolto `reword`; rilettura della voce sospesa; correttore ungherese sempre acceso; cache cancellate solo a fine produzione.

**Fatto e problemi risolti**

- Il livello di ragionamento di Chat, Agente e passi di piano non arrivava ai provider (bug trovato e corretto).
- Tolti i tetti sulla risposta da circa 35 chiamate; Target Loop davvero `none`.
- Il controllo di rilettura della voce (`voice_check`) è spento di default: una frase senza ripresa valida usa la migliore e la produzione non si ferma.
- Pixabay si cerca con la chiave API; il vuoto di una ricerca resta vuoto per l'edizione; le cache si cancellano solo a fine produzione.
- Copie della skill in Videonews allineate.

**Problemi futuri previsti e come pensiamo di risolverli**

- Una chiamata in errore della ricerca stock è salvata come «niente trovato»: da decidere se contarla così.

### 93. Test che falliscono anche senza le mie modifiche (12) (fatto)

Verificato sull'ultimo commit in un albero a parte: 9 test falliscono anche lì (`test_darkweb_runtime` ×6 perché la porta è occupata dal servizio acceso, `test_cold_tools`, `test_digest`, `test_lessons_wiring`); altri 3 erano già noti: due di `test_newscast_plan` (46 domande invece di 45) e `test_requirements_cover_imports` (`pynvml` contro `nvidia-ml-py`, del VRAM Explorer).

**Fatto e problemi risolti**

- Provato su `HEAD` in un worktree separato: stesso esito per i 9, quindi non vengono da questo lavoro.
- I due test della roadmap fallivano già (stato `todo` non valido): corretti.
- 1 dicembre: i 12 test passano (69 in `test_darkweb_runtime`, `test_cold_tools`, `test_digest`, `test_lessons_wiring`, `test_newscast_plan`, più i 3 di `test_requirements_cover_imports`); li aveva sistemati il commit cd6b707f4 del 30 novembre.

**Problemi futuri previsti e come pensiamo di risolverli**

- Il giro completo è stato fatto a pezzi con un limite di tempo, perché un giro unico era rimasto bloccato: l'esito per area è nel diario.

### 94. Tutto il lavoro del 29-30 novembre è da committare (fatto)

Profili di inferenza, mod, righe dei prossimi passi, schermata Android, correzioni del telegiornale e del terminale sono in modifiche non committate; il servizio acceso non le usa finché non lo riavvii.

**Fatto e problemi risolti**

- 1 dicembre: controllato, tutti i file tracciati sono committati e master è uguale a origin/master. Restano fuori solo file non tracciati che non sono nostri (copie di configurazione, `target/` di agent-browser, `unsloth_compiled_cache/`).

**Decisioni e punti aperti**

- Si committa solo quando lo chiedi, con percorsi espliciti.

**Problemi futuri previsti e come pensiamo di risolverli**

- Una release dopo di questo andrebbe preparata: la 2.4 non contiene niente del 27-30 novembre.

### 95. Mod: cosa manca per chiuderli (fatto)

Dopo C1–C8: eventi dei piani e delle skill (contratto `tadamoo`), mod nella Chat solo modello, hook classici, HTML libero in WebView su Android, eventi e chiamate non ancora risposti, prova sull'app vera (C9).

**Fatto e problemi risolti**

- Vedi 85: gli eventi dei piani e delle skill sono fatti nella parte che il programma decide da sé; il resto dell'elenco dipende da mod di terzi che oggi non ci sono.

**Decisioni e punti aperti**

- Il corpus di mod di terzi oggi è quasi vuoto; i sette mod ufficiali non girano per intero.
- Vedi 85.

**Problemi futuri previsti e come pensiamo di risolverli**

- Elenco preciso in `docs/mods/README.md`; coda delle prove in `tests/QUEUE_daytime.md`.

### 97. Scrittura a parti: non partire da sola, non scendere a spirale, una cosa per volta (fatto)

Dallo studio del 63. Proposte, non applicate: (1) l'avvio automatico deve rispettare «prima fammi domande», «parti al mio via», ricerca e piano prima; (2) il target di una parte non deve scendere a ogni parte corta senza risalire; (3) una parte di continuazione deve ricevere solo la sua porzione e un titolo; (4) due file (inglese e italiano) o due testi separati; (5) il nome del file dato dall'utente; (6) la revisione a pezzi piccoli e le correzioni una per una costano circa 480 chiamate e non tolgono i duplicati.

**Fatto e problemi risolti**

- 1 dicembre, verificato nel codice da `oracle`: tutti e sei i punti erano già fatti (avvio che rispetta «prima domande», `next_size` che risale, ripartizione con titolo, un file per lingua, nome del file dato, correzioni senza duplicati).

**Decisioni e punti aperti**

- Da decidere con te quali di queste fare e in che ordine.

### 98. Memorie: ambito per sessione, soglie di lettura, supposizioni, accumulo (fatto)

Dallo studio del 63. Proposte di oracle, non applicate: dare un ambito alle note di progetto (una cartella o un database per conversazione, oppure l'id della sessione nella nota) e non salvare note di «stato» come memoria; non iniettare nulla sotto un numero di parole significative e togliere la regola «few and covers»; soglia relativa alla richiesta e parole intere per le memorie personali; non iniettare in automatico le supposizioni (guess); sostituire l'iniezione precedente invece di aggiungerne una nuova a ogni turno; scrivere in un registro quando `memory_rank` non parte.

**Fatto e problemi risolti**

- 1 dicembre: `remember` dice che lo stato non è una nota; le memorie personali si cercano su parole fino a sette lettere e servono una quota della richiesta (non meno di due parole); l'ultimo rank saltato è in `self_status`. Gli altri tre punti erano già fatti (verifica di `oracle`).

**Decisioni e punti aperti**

- Da decidere con te: come si scrivono, come si leggono, quando si inseriscono.

### 99. Il libro scritto resta nella storia della conversazione: ogni passo lo rimanda (fatto)

Dallo studio del 63. Dopo una risposta lunga, in storia dovrebbero restare solo un segnaposto con il percorso del file e un riassunto; oggi restano 1,13 milioni di caratteri e ogni passo rimanda circa 340.000 token. È lo spreco evitabile più grosso.

**Fatto e problemi risolti**

- Verificato il 2 dicembre: fatto il 30 novembre (7f685facb e codice collegato): dopo un testo lungo la storia tiene la mappa, dove sta e come finisce; il modello rilegge le parti con read_file.

**Decisioni e punti aperti**

- Da decidere con te: segnaposto al posto del testo lungo, e se compattare prima dell'80%.

### 100. Terminale `tadamoo`: i comandi con la barra della Chat, con menu e descrizione (fatto)

30 novembre. Nel `tadamoo` e dopo il prefisso § tutti i comandi con la barra della Chat, con menu a scorrimento e una breve descrizione in italiano; ogni comando fa nel terminale quello che fa nella GUI, niente apre il browser. Fatto e provato con tasti finti in PowerShell 7 e 5.1 e contro un server vero; da provare con le tue mani in una console vera. 30 novembre sera: prompt su più righe, frecce, parole, cronologia, scrittura mentre l'agente lavora e testo a colori.

**Fatto e problemi risolti**

- Elenco dei comandi dal server (`GET /api/agent/commands?lang=it`, 34 comandi più le skill trovate) e esecuzione di una riga (`POST /api/agent/sessions/ID/cli-command`): `tadamoo/slash_catalog.py` e `serve/cli_commands.py`, con i testi dei risultati in italiano e inglese.
- Modulo PowerShell: lettore di riga con il menu sotto la riga (Su e Giù scorrono, lettere restringono, Tab completa, Invio esegue o completa, Esc chiude), Tab dopo `§ /` apre lo stesso menu, `§ /effort high` e `§§ /status` eseguono il comando, una barra che non è un comando va all'agente come domanda.
- Comandi: help, clear, model, effort, mode, plan, permissions, settings, status, context, compact, audit, tools, hooks, mcp, reload-*, memory, tasks, rag, copy, export, rename, branch, resume, stop, plans, skills, council, init, review, security-review, research e le skill.
- Il livello di ragionamento all'avvio: `tadamoo -Effort high` o `effort` in `terminal.json`; `/effort` lo cambia.
- Test: 7 per i comandi, 16 controlli del modulo in due PowerShell (menu, editor, server vero con motore finto).
- Prompt: Invio invia, Maiusc+Invio o barra rovesciata+Invio vanno a capo; frecce sinistra e destra tra i caratteri, Ctrl+frecce a parole, Maiusc+Canc toglie una parola, Su e Giù tra le righe del prompt e poi tra i prompt precedenti (la bozza non si perde).
- Scrittura durante il lavoro: una riga mandata mentre l'agente lavora la vede l'agente come nella Chat (unita, in coda o prima di tutto) e il terminale dice cosa ha deciso; un comando con la barra scritto allora viene eseguito subito; il testo a metà resta nel prompt.
- Colori: le risposte sono Markdown disegnato dal server con la libreria `rich` (titoli, grassetti, elenchi, tabelle, citazioni, codice con la sintassi); i passi dell'agente sono colorati per tipo di lavoro (cyan guardare, giallo cambiare, magenta comandi, blu web).
- Test: 9 controlli nuovi del prompt e uno del lavoro in corso con un server finto, in PowerShell 7 e 5.1; 3 test del renderer.
- Server che non risponde: una richiesta degli eventi senza risposta (timeout di 60 secondi, connessione rifiutata o errore del server) non chiude più il terminale né annulla il lavoro dell'agente; il terminale lo dice, continua a chiedere e dice quando il server risponde di nuovo (Ctrl+C ferma il lavoro). Visto il 30 novembre sera con una compilazione pesante in corso. Test nuovo con un server finto che risponde 503 tre volte, in PowerShell 7 e 5.1.

**Decisioni e punti aperti**

- Descrizioni in italiano; nessun comando apre il browser (ordine dell'utente, 30 novembre).

**Problemi futuri previsti e come pensiamo di risolverli**

- Il disegno del menu su una console vera (colonna, righe che scorrono, riga lunga) non è provato: la prova usa tasti finti; è in `tests/QUEUE_daytime.md`.
- Il modulo sorgente è in `C:\Projects\API-CLI`: i file sono copiati ma non committati là, la versione 0.4.0 non è cambiata e il setup prende il modulo dal tag su GitHub: serve un nuovo tag.
- Non ancora nel terminale: `/wallet`, `/diff`, `/checkpoints`, `/rewind`, `/branches`, `/skilluse`, `/start-learn-skill`, `/stop-learn-skill`, `/install-skill` (vedi il task 104).
- Il cursore col mouse non c'è: la console lo permette (modo di ingresso del mouse) ma toglie al terminale la selezione e la copia mentre il prompt è aperto, e non si può provare senza una console vera; aspetta la tua parola.
- Non ho potuto provare il disegno del prompt su più righe in una console vera (righe che scorrono, finestra stretta, caratteri larghi): la prova usa tasti finti.
- Ho letto «/+Invio» come barra rovesciata+Invio (come in Claude Code); se intendevi la barra normale dimmelo: confligge con i comandi.
- Non so perché il server non abbia risposto per 60 secondi su una rotta che prende solo un lock: se succede ancora, serve il log del servizio di quel momento.

### 101. Livello di ragionamento delle funzioni (feature) e dei comandi da terminale (fatto)

30 novembre. Il livello di ragionamento di ogni funzione (31) è un'impostazione del profilo come le altre: valore del programma (none; max per scrivere skill e mod), poi quello del profilo, poi la differenza del componente che chiama; sezione «Funzioni» nel pannello della pagina e nella schermata Android; dal terminale `/settings` e `/effort`.

**Fatto e problemi risolti**

- `tadamoo/function_levels.py`: catalogo, valori predefiniti, `level` ed `extra`; 40 punti di chiamata ora leggono il livello invece di averlo scritto nel codice.
- Chiavi `fx_NOME` nei profili e nei componenti: nessun valore (il fornitore decide), differenza in rosso con «ripristina», valori sbagliati rifiutati.
- Il processo di ogni conversazione riceve i livelli (`--function-levels`) e ne sente il cambio dal vivo; un lavoro del server senza conversazione legge il Machine Default.
- Test: 7 test nuovi, la pagina nel browser vero a tre dimensioni (36 controlli) e il test Flutter.

**Decisioni e punti aperti**

- Interpretazione scelta: il «parent» che prevale è il componente che chiama (conversazione, piano, skill, archivio) con le sue differenze; se non era quello che intendevi, dimmelo.

**Problemi futuri previsti e come pensiamo di risolverli**

- Il livello delle funzioni che girano nel server per una conversazione precisa (per esempio le skill dei piani) oggi segue il Machine Default, non quello della conversazione.
- Non provato sull'app Android installata né con una chiamata vera: è in `tests/QUEUE_daytime.md`.

### 102. Ogni chat lavora in una cartella sua dentro la cartella della Chat (fatto)

30 novembre, richiesta dell'utente (non era stato fatto: tutte le chat senza cartella condividevano `chat-workspace`). Ora una nuova conversazione senza cartella lavora in `chat-workspace/ID`: le sue note, gli artifacts e l'audit sono suoi; il progetto (archivi RAG, registro dei lavori aperti, hook, server MCP e skill di progetto) resta quello della Chat.

**Fatto e problemi risolti**

- Il processo parte con `--workspace` la cartella sua e `--project-workspace` la cartella della Chat; il campo `workdir` del record esisteva già per le copie di lavoro.
- Un ramo (branch) di una chat riceve una cartella sua con i file del padre (senza `.tadamoo`).
- Le domande senza strumenti (ask_only) e le conversazioni con una cartella indicata non cambiano.
- Test: 2 nuovi in `serve/tests/test_agent_sessions.py` e 2 in `tests/test_project_workspace.py`; 84 test delle sessioni e 94 del server verdi.

**Problemi futuri previsti e come pensiamo di risolverli**

- Vale per le conversazioni create dopo il riavvio del servizio: le vecchie restano nella cartella comune.
- Le note di progetto diventano per conversazione (non più condivise tra le chat); le memorie personali restano globali.
- Cancellare una conversazione non cancella la sua cartella di lavoro (ci sono i tuoi file).

### 103. Piano di correzione dello studio 63 (fasi F0-F3), da decidere (fatto)

30 novembre, piano scritto con la sessione oracle, nulla applicato. F0 misura (id di sessione e di richiesta in audit e consumi); F1 quick win in 3 worktree (memorie, avvio e nome del libro, segnaposto nella storia); F2 strutturale (parti a finestra mobile, niente spirale, continuazioni, revisione raggruppata, stato con i file consegnati); F3 (ambito delle note, soglie di compattazione assolute, seconda lingua come adattamento). Stima per lo stesso libro: 583 chiamate → circa 110-140, prompt 38 milioni → 2-4 milioni di token.

**Fatto e problemi risolti**

- Fatto dello studio: il longform rimanda il libro intero a ogni parte (15 milioni di token di prompt solo per le 94 parti, da 4.167 a 330.280 per parte) finché non passa alla modalità a finestra mobile al 60% della finestra.
- Il segnaposto al posto del libro nella storia porterebbe le 36 chiamate seguenti da circa 340.000 a circa 10.000 token l'una (-97%).
- Verificato il 2 dicembre: il piano è stato applicato il 30 novembre in master (F0 ecff81488 id di conversazione e richiesta in audit e consumi; parti senza spirale e correzioni insieme bdc766ada, d1de321ae; lunghezza chiesta ed avvio eacdd101b; testi lunghi come file nella storia 7f685facb; note per argomento 2c564905d, d2d645c7e, e9e3a2701, 27565469e; cartella e stato per conversazione 0eca699e4, 3dbe04620). Il ramo fix/chat-efficiency non ha commit propri.

**Decisioni e punti aperti**

- 1. Testo lungo: scheda di conferma sempre (accettata da sola se nessuno guarda), invece di partire da sola? Raccomandato: sì.
- 2. Dopo un testo lungo, in storia solo segnaposto e file, con la pagina che mostra il testo dal file? Raccomandato: sì.
- 3. Compattazione: oltre all'80% della finestra, una soglia in token assoluti (partenza da 150-200 mila) e una per il singolo messaggio enorme (20 mila)? Raccomandato: sì.
- 4. Note di progetto: database per conversazione (fatto per le nuove chat dal task 102) o condiviso con filtro? Raccomandato: per conversazione.
- 5. Revisione del longform: solo correzioni raggruppate per pezzo, senza tetto; seconda lingua come adattamento dal testo finito. Raccomandato: sì.

**Problemi futuri previsti e come pensiamo di risolverli**

- Non verificato: che la modalità a finestra mobile non peggiori la coerenza tra capitoli lontani; che le continuazioni senza titolo siano la causa dei duplicati; la causa del passaggio a glm-5.4 con 378 mila token senza cache.

### 104. Terminale: i comandi della Chat che mancano (wallet, diff, checkpoints, rewind, rami, skill personali) (fatto)

1 dicembre: aggiunti al terminale `/diff` (`/changes`), `/checkpoints` (modo, elenco, `restore N`), `/rewind` (`/undo`: elenco delle richieste, `N`, `N yes`), `/branches` e `/wallet` (solo nomi, mai valori). Restano senza equivalente `/install-skill`, `/skilluse`, `/start-learn-skill`, `/stop-learn-skill`: aprono pannelli o registrano lo schermo.

**Fatto e problemi risolti**

- Cinque comandi nuovi in `serve/cli_commands.py` e `tadamoo/slash_catalog.py`, con 5 test in `tests/test_cli_commands.py`.
- 1 dicembre: aggiunti `/install-skill` (elenco, accendi/spegni, togli con yes, indirizzo o nome letto prima e installato con yes), `/skilluse` (esegue una skill personale con `campo=valore` e il terminale ne mostra l'andamento), `/start-learn-skill` e `/stop-learn-skill` (contano le richieste e a fine chiedono al modello di fare la skill con il suo strumento). 4 test.

**Decisioni e punti aperti**

- Da decidere: quali valgono la pena in un terminale e in che forma (testo, elenco numerato).
- La creazione guidata di una skill dalle richieste (la finestra di modifica della GUI) non ha un equivalente nel terminale: la fa il modello con il suo strumento e mostra il risultato prima di tenerla.

### 105. Sessioni del terminale in Agentic coding: più sessioni per cartella, /resume, --continua, nomi generati e rinominabili (fatto)

Richiesta del 30 novembre sera, fatta lo stesso giorno. Le sessioni avviate da `tadamoo` ora restano, con un nome del generatore, e stanno nell'elenco di Agentic coding con le altre della stessa cartella; `tadamoo --continue` (o `--continua`) riprende l'ultima della cartella e mostra la storia; `/resume` e `/rename` funzionano dal terminale e dalla finestra. Da provare in una console vera e con il servizio riavviato.

**Fatto e problemi risolti**

- Il server dà un nome a ogni sessione nata dal terminale (`origin: terminal`): un aggettivo e un nome, mai uguale a uno già in uso (`tadamoo/namer.py`, liste di parole di unique-namer, MIT, in `tadamoo/namer_words.py`).
- La cartella della sessione del terminale entra tra quelle di Agentic coding: la colonna le raggruppa già per cartella, quindi più sessioni nella stessa cartella stanno sotto la stessa cartella.
- Il terminale non cancella più la conversazione all'uscita né quando ne comincia un'altra: si cancella solo una in cui non è stato detto niente.
- `tadamoo --continue` / `--continua` / `-Continue`: riprende l'ultima conversazione usata nella cartella (anche una aperta da Agentic coding) e mostra la storia con gli stessi colori; senza parametri se ne apre una nuova.
- `/resume` elenca le conversazioni della cartella (`/resume all`: di tutte), `/resume N` passa a una e ne mostra la storia; nella finestra Agentic coding `/resume` elenca quelle della cartella aperta. `/rename` rinomina.
- Modulo API-CLI 0.6.0 (README aggiornato); test: nomi, creazione dal terminale, `/resume`, due nuovi controlli del terminale (28).

**Decisioni e punti aperti**

- Senza parametri `tadamoo` apre una sessione nuova; con `--continua` riprende l'ultima usata in quella cartella.
- Con `--continue` o con /resume il terminale carica e mostra la storia della sessione (i messaggi e le risposte già scambiati, con gli stessi colori), poi si prosegue da lì.
- Più sessioni nella stessa cartella: nella barra delle sessioni di Agentic coding stanno tutte sotto la stessa cartella.
- Nomi dati dal generatore di nomi delle release, rinominabili come in Claude Code (/rename).
- Deciso (30/11): il parametro si accetta sia `--continue` sia `--continua`.
- Scelte mie, non contestate: l'indice per cartella sono le sessioni del server filtrate per cartella (un solo elenco per terminale, Agentic coding e telefono); il generatore di nomi è dentro il programma.
- Le sessioni vecchie del terminale, titolate «terminal», restano come sono.

**Problemi futuri previsti e come pensiamo di risolverli**

- Non provato in una console vera (editor, colori della storia lunga) né sul servizio in uso, che ha ancora il codice vecchio fino al riavvio. L'app Android non ha un elenco di sessioni di Agentic coding: nulla da raggruppare lì.

### 106. Agentic coding sa di poter andare sul web: il prompt lo dice, non dice che non può (fatto)

Richiesta del 1 dicembre. Gli strumenti web c'erano già (`browse_url` legge una pagina, `search_web` cerca), ma il blocco «cosa sai di te» elencava solo «no browser tools» tra le cose non disponibili e il modello ne deduceva di non poter andare online. Ora il prompt dice che può usare il web, e la voce sul browser nomina solo ciò che manca davvero. Vale per le sessioni nuove, dopo il riavvio del servizio.

**Fatto e problemi risolti**

- Nuova riga nel blocco «About yourself» (`tadamoo/awareness.py`, `web_line`): «You can use the web», con i nomi degli strumenti davvero registrati (`search_web` solo se c'è un motore di ricerca) e l'ordine di non dire che non può andare online.
- La voce sul browser ora dice «no interactive browser (clicking, forms, signing in)»: manca solo il browser che clicca e compila, non il web.
- Test: la riga nomina solo gli strumenti che esistono e compare nel prompt dell'agente costruito (`tests/test_awareness.py`).

**Decisioni e punti aperti**

- Scelta mia: la riga è costruita dagli strumenti registrati, come quella sui documenti, così non nomina mai uno strumento assente.

**Problemi futuri previsti e come pensiamo di risolverli**

- Non provato con il modello vero: il servizio in uso ha ancora il codice vecchio fino al riavvio. Se una sessione in cui il browser è spento rifiuta ancora un sito, il rifiuto viene da un'altra regola (permessi o rete privata), non dal prompt.

### 107. Terminale: `tadamoo --continue` e `tadamoo "compito"` finivano in -Effort; l'incolla di più righe inviava (fatto)

1 dicembre, segnalato da te. Nel modulo 0.6.0 nessun parametro di `Invoke-TaDaMoo` aveva `Position`: la prima parola dopo il comando andava in `-Effort` (che accetta solo none…auto) e dava «Cannot validate argument». Ora `$Task` è in posizione 0. In più ogni a capo di un testo incollato ora è una riga nuova nel prompt e non invia; un Tab incollato diventa 4 spazi. Modulo 0.6.1 committato in locale in `C:\Projects\API-CLI`.

**Fatto e problemi risolti**

- Provato in pwsh e in Windows PowerShell che `--continue`, `--continua`, un compito, più parole e `-Effort high compito` si legano ai parametri giusti.
- Nuovo controllo in `tests/terminal_slash_check.ps1` (29 controlli) per le righe incollate e per un Enter premuto da una persona.

**Decisioni e punti aperti**

- Un Enter è parte di un incolla se arriva senza attesa dopo l'ultimo disegno dell'editor o con altri tasti già in coda; solo sulla console vera, non nei controlli con tasti dati a mano.

**Problemi futuri previsti e come pensiamo di risolverli**

- Né la correzione dei parametri né l'incolla sono provate in una console vera da una persona. Il modulo 0.6.0 è dentro i pacchetti 3.2 già compilati (bozze non pubblicate): vanno rifatti con 0.6.1 prima di pubblicare. Tag e push di API-CLI aspettano il tuo via.

### 108. Avvio di TaDaMoo con il server già acceso, «Scarica modello» in Models e in Admin, accendi/spegni Basalt in Admin (fatto)

1 dicembre. Fatto in codice, da provare sull'app vera: (1) lanciando l'app con il server già acceso (servizio o processo) si collega e basta, senza la finestra delle tre scelte e senza la domanda sull'amministratore; l'opzione `--attach` e l'interruttore `-Attach` dello script non servono più e sono tolti. (2) Il pulsante «Scarica modello» in Models (in alto) e in Settings > Admin apre l'elenco dei download. (3) In Admin una scheda «Basalt (il motore)» con lo stato e un solo pulsante accendi/spegni (`GET|POST /api/admin/engine`). (4) Spento, Basalt riparte da solo a una richiesta di caricamento: vale, tranne per un server avviato in attesa (standby), vedi 109.

**Fatto e problemi risolti**

- Desktop: `Native.RunningServers()` prima della domanda sull'amministratore e collegamento diretto in `Begin()`; compila senza errori.
- Admin: `GET|POST /api/admin/engine` (spegni: scarico tra una richiesta e l'altra, rifiutato se risponde; accendi: il caricamento automatico del Loader, solo dal PC del server) con 4 test; pulsanti e testi in italiano e inglese.

**Decisioni e punti aperti**

- Lo spegnimento resta una scelta tua: l'avvio da solo scatta solo a una richiesta di caricamento, mai da sé.

**Problemi futuri previsti e come pensiamo di risolverli**

- Non provato sull'app installata né con il motore vero: spegnere Basalt dal vivo ferma il modello del servizio in uso, quindi la prova la fai tu quando vuoi. Il servizio acceso non è stato toccato.
- Un server avviato in standby (il servizio all'avvio del PC) risponde ancora «carica dal Loader» alle richieste: vedi 109.

### 109. Provider locali (Basalt, LM Studio, vLLM, llama.cpp): il prompt carica il modello, dopo X minuti di inattività lo scarica; impostazioni in Models > Providers (fatto)

1 dicembre. Fatto e provato con test (9 nuovi), non sul servizio vero. Se il provider primario è Basalt, un prompt carica il Machine Default (anche da un server in standby, e anche dal client `tadamoo`, da `§§` e da Agentic coding, che passano dallo stesso punto); con un primario fuori dal PC il prompt va lì e la GPU resta libera. In Models > Providers, per Basalt, LM Studio, vLLM e llama.cpp: casella «scarica da solo» e minuti senza richieste.

**Fatto e problemi risolti**

- Esiste già: Basalt si ricarica da solo a una richiesta quando è stato scaricato (`--idle-unload` in secondi, scarico tra una richiesta e l'altra), ma l'impostazione non è in Models > Providers.
- LM Studio: ogni richiesta porta `ttl` (secondi) e lo scarico lo fa lui. vLLM: `POST /sleep?level=1` e `/wake_up` (solo se avviato con la modalità sleep), altrimenti si chiude il suo processo (solo se la riga di comando contiene «vllm») e, con il comando di avvio dato nel provider, riparte da solo. llama.cpp: lo ferma e lo riavvia il server. Basalt: scarico tra una richiesta e l'altra.
- Ricerca fatta online per LM Studio (TTL e `lms unload`) e vLLM (sleep mode): la fonte è nella documentazione dei due programmi.

**Decisioni e punti aperti**

- Da decidere con te, perché cambia cosa succede al servizio acceso all'avvio del PC: oggi un server avviato in standby (nessun modello caricato all'avvio) risponde «carica dal Loader» a un prompt. Proposta: un prompt lo carica (il Machine Default), l'avvio del PC continua a non caricare nulla.
- Da decidere: come si scarica LM Studio (ha il suo scarico via API) e vLLM (nessuno scarico: solo fermare il processo, che oggi non avviamo noi). Proposta: LM Studio con la sua API; llama.cpp lo avviamo e fermiamo noi; vLLM solo se ci dai il comando (o il servizio Windows, per esempio «vLLMManager») per avviarlo e fermarlo.
- Proposta: l'attesa è per provider (Basalt, LM Studio, vLLM, llama.cpp), minuti, 0 = mai; il conteggio parte dall'ultima richiesta di quel provider; mai scaricare con una richiesta in corso.
- Deciso da te: il prompt carica il Machine Default solo se il primario è Basalt; con un provider cloud primario va al cloud.

**Problemi futuri previsti e come pensiamo di risolverli**

- Con lo scarico automatico la prima richiesta dopo una pausa aspetta il caricamento da freddo: va detto all'utente nella barra di stato.
- LM Studio e vLLM non si possono provare senza il tuo permesso: avviano e fermano programmi tuoi.
- Non provato con LM Studio, vLLM e llama.cpp veri: avviano e fermano programmi tuoi. Il servizio acceso ha ancora il codice vecchio fino al riavvio.

### 110. Terminale: le domande dell'agente si fanno nel terminale, non nella pagina (fatto)

1 dicembre. Una card di domande dell'agente (`ask_user`) e un codice richiesto (secondo fattore) ora si rispondono nel terminale: numeri per le opzioni, Invio per la consigliata, `0` salta tutto, `c` risponde nella chat; la risposta torna al server come la manda la pagina. Prima il terminale scriveva «answer it in the TaDaMoo page».

**Fatto e problemi risolti**

- `ConvertTo-TaDaMooCardAnswer` nel modulo 0.6.1, con un controllo nuovo in `tests/terminal_slash_check.ps1` (30 controlli, pwsh e Windows PowerShell).

**Problemi futuri previsti e come pensiamo di risolverli**

- Non provato con una domanda vera dell'agente in una console vera.

### 112. Windows: l'harness senza motore di inferenza prende il posto del pacchetto «solo GUI» (fatto)

1 dicembre, su tua richiesta. Il pacchetto «solo GUI» non serviva a molto senza harness: ora c'è un setup con app, server, Python e componenti aggiuntivi, senza `bin\` (niente motore né librerie CUDA), 316 MB invece di 771. L'app, se non trova `bin\basalt.exe`, avvia da sola il server Python in standby e risponde tramite i provider. Si costruisce con `compile_and_package.ps1 -NoEngine`, stessa versione, progetto e cartella propri.

**Fatto e problemi risolti**

- Provato: il server parte da solo senza motore e dice `engine_installed: false`; il setup e l'app compilano; la pagina `docs/windows-harness.md` spiega il pacchetto.

**Problemi futuri previsti e come pensiamo di risolverli**

- Il setup non è stato installato su un PC vero: lo prova tuo padre, poi tu.

### 113. Nessun dato personale nel repository e nei pacchetti (fatto)

1 dicembre, su tua richiesta. Scansione dei file tracciati e dei pacchetti (cartelle dei setup Windows, archivio Linux, APK con i binari) contro i tuoi valori veri (chiavi, password, token, indirizzi) e contro i formati tipici. Nessuna chiave, password o token tuo. Tolti dai file: gli indirizzi Tailscale e di casa dei tuoi dispositivi, il nome del PC, il tuo utente in alcuni percorsi, un indirizzo email scritto per errore nel diario; l'app Android non porta più l'indirizzo del Raspberry (resta il nome `raspstart`).

**Decisioni e punti aperti**

- Deciso da te: la storia dei commit resta com'è (niente force-push); i file e i pacchetti sono puliti.

**Problemi futuri previsti e come pensiamo di risolverli**

- Gli indirizzi e l'email restano nella storia pubblica dei commit di GitHub. Restano nei file solo l'email di contatto pubblica (LICENSE, README) e indirizzi d'esempio.

### 116. Gestore di TaDaMoo al posto del servizio Windows: avvio, riavvio se cade, comandi senza amministratore (fatto)

2 dicembre, su tua richiesta. Oggi TaDaMoo è il servizio NSSM `TaDaMoo` (account .tain, sessione 0, avvio automatico): fermarlo o riavviarlo chiede un PowerShell da amministratore, il processo non si vede bene, la GUI deve agganciarsi. Proposta: un gestore piccolo che parte con il sistema, avvia il server, lo riavvia quando cade per errore o per sbaglio, e risponde a comandi dati da utente normale (spegni, riavvia, spegni fino al prossimo avvio, avvio automatico sì o no) attraverso un canale locale protetto per il tuo utente. Niente costruito.

**Fatto e problemi risolti**

- Fase 1 fatta il 2 dicembre: TaDaMooSupervisor.exe (tools/windows/supervisor), servizio al posto di NSSM con riavvio dopo una caduta, spegnimento fino ad Avvia, avvio automatico, comandi dal canale senza amministratore; provato in console con un server finto (tests/test_supervisor.py). Da installare con un PowerShell da amministratore (docs/windows-supervisor.md).
- Fasi 2-4 fatte il 2 dicembre (da installare: Install-Supervisor.ps1 da un PowerShell da amministratore, una volta): aiutante elevato nel gestore (comandi run e cancel sul canale; al livello admin shell_command e run_code passano di lì quando TaDaMoo non è elevato); icona unica TaDaMooTray.exe (tools/windows/tray) che parte al login, avvia il servizio voce, ha accendi/spegni/riavvia/avvio automatico, carica un modello locale come principale, scarica tutto tornando al cloud di prima, sceglie il principale, chiede di scaricare il modello locale quando il principale è nel cloud; l'app TaDaMoo.exe resta solo la finestra quando l'icona c'è e chiede al gestore di accendere o spegnere. Test: tests/test_supervisor.py (3).
- Installato da te il 2 dicembre (Install-Supervisor.ps1): servizio TaDaMoo sul gestore, icona all'accesso. Corretto lo stesso giorno: a server spento il menu del fornitore principale elenca tutti i fornitori.

**Decisioni e punti aperti**

- Deciso da te il 2 dicembre: il gestore parte prima del login (lavori, cron, piani e uso da remoto senza entrare in Windows).
- Deciso da te: icona nascosta nella barra per il gestore: spegni, riavvia, avvio automatico sì/no, accendi, stato.
- Deciso da te: l'icona di TaDaMoo resta e aggiunge: caricare o scaricare un modello locale e metterlo come fornitore principale; scaricare i modelli e spegnere i motori, tornando al modello in cloud usato prima; scegliere il fornitore principale; con un principale in cloud e un modello locale caricato, una finestra chiede se scaricare il modello e spegnere il motore.
- Deciso da te: cliccare l'icona di TaDaMoo con TaDaMoo già acceso apre solo la finestra e si collega, nessuna seconda istanza.
- Deciso da te: un aiutante elevato sempre disponibile, senza UAC, per il livello admin degli script e per ogni operazione da amministratore; TaDaMoo deve avere il massimo accesso al sistema operativo.
- Deciso da te: una sola icona nella barra, quella del gestore, con anche i comandi di TaDaMoo; se TaDaMoo è spento, ogni comando tranne Spegni lo accende prima. L'app di TaDaMoo resta solo la finestra; il servizio voce lo avvia il programmino dell'icona.

**Problemi futuri previsti e come pensiamo di risolverli**

- Prima del login non esiste un desktop: server e gestore girano nella sessione 0; le icone nella barra sono un programma piccolo che parte al tuo accesso e parla col gestore.
- Installare il nuovo servizio richiede una volta i diritti di amministratore (UAC davanti a te).
- Un agente con diritti pieni da amministratore che legge pagine web: un'istruzione nascosta può arrivare a tutto il sistema; i livelli di permesso restano il cancello, come oggi.
- Trovato il 2 dicembre: il riavvio usava il codice 75 come il cambio di modello del Loader e ripartiva caricando il modello; corretto con il codice 76 (tadamoo/restart.py, Avvia-TaDaMoo.ps1). Il gestore nuovo deve tenere distinti i due casi.

### 117. Revisione dei menu delle Impostazioni: ogni impostazione in un solo posto, sottomenu coerenti (fatto)

2 dicembre, su tua richiesta: molte funzioni compaiono in troppi posti e il sotto-sottomenu di Voce/Avatar (Comune, Voce, Telefono, Avatar, Riunioni, Chat) non è coerente con il sottomenu sopra. Prima l'inventario di tutte le funzioni per sottomenu e sotto-sottomenu, poi i doppioni (stesso parametro in più posti: uno solo), le differenze vere di uso tenute, e una proposta ad albero con tabelle e motivi. Passato alla sessione Oracle; la proposta va in docs/plans/settings_review/.

**Fatto e problemi risolti**

- Proposta di Oracle consegnata il 2 dicembre (docs/plans/settings_review/, 9 file): oggi 15 voci, circa 250 impostazioni (stima), 12 parametri in più posti (8 verificati, 4 probabili), 22 concetti sparsi (il livello di permesso in 6 posti), 8 sezioni fuori posto. Proposta: 10 voci in Impostazioni, nessun terzo livello, la voce come scheda «Voce e avatar» con 5 sottoschede, una pagina Permessi, Connettori, Modelli, Conoscenza, Contatti e Piani con le loro impostazioni.
- Fatto il 2 dicembre (da provare nel browser vero da te; nessuna rotta né dato salvato cambia): Impostazioni con 9 voci (Generale, Assistente, Permessi, Personalità, Memorie, Ricerca web, Rete e accesso, Sistema, Portafoglio); scheda «Voce e avatar» con Prova, Conversazione vocale, Avatar, Riunioni, Telefonate; nuova scheda «Canali di messaggi» (Telegram, Riga di comando); Benchmark, cartelle dei modelli, motore Basalt, analisi visiva e modelli vocali di supporto in Modelli; Skill, App MCP, Importati, fonti e ricerca online in Connettori; Conoscenza e Piani con la loro sottoscheda di impostazioni; VRAM prestata in Monitor > VRAM Explorer; pagina Permessi con i livelli di ogni canale (altrove in sola lettura); analisi del prompt in sola lettura in Assistente; «Valori di partenza delle conversazioni» al posto del secondo «Machine Default»; voce del lettore della Chat impostabile; livello di ragionamento tolto ai provider locali.
- Chiuso il 2 dicembre: rubrica delle telefonate in Contatti; uscita privata accanto agli archivi della voce; porta del Loader in sola lettura con il collegamento a Rete e accesso; preset di inferenza mostrato come «Valori di partenza di questo PC»; nomi allineati nell'app Android e nella finestra desktop; ogni testo che nominava un posto vecchio nomina quello nuovo. Tolti anche i documenti di riferimento, l'embedding E5 del servizio voce e i documenti delle personalità.

**Decisioni e punti aperti**

- Deciso da te: un parametro si imposta in un solo posto; più posti solo per usi davvero diversi (voce del telefono, dell'avatar, della chat vocale, del lettore delle risposte); un sotto-sottomenu esiste solo se serve e con le sole voci del suo sottomenu.
- Decise da te il 2 dicembre (docs/plans/settings_review/08_risposte.md): scheda «Voce e avatar» con 5 sottoschede; analisi del prompt nella barra della Chat; Telegram in un canale delle chat web con scheda propria; ragionamento dei motori locali nel Loader, dei fornitori in cloud in Providers; voce del lettore della Chat predefinita ma impostabile; Permessi come proposto; «Machine Default» resta il nome del profilo di caricamento. Riassumi un testo: non deciso. Refactor da fare, controllando che nessuna impostazione vada persa.

**Problemi futuri previsti e come pensiamo di risolverli**

- Restano: rubrica delle telefonate da unire a Contatti; uscita privata delle riunioni ancora in Riunioni; porta del server nel Loader non ancora in sola lettura; nomi nelle app Android e desktop da allineare.

### 119. Rifacimento del sito alcore.hu, pubblicato su tadamoo.com/alcore (fatto)

3 dicembre, su tua richiesta: stessa sostanza e stesse foto di alcore.hu, grafica nuova da agenzia con elementi in movimento, poi pubblicazione su tadamoo.com/alcore.

**Fatto e problemi risolti**

- 3 dicembre: pagina principale rifatta (HTML, CSS, GSAP), provata su desktop e telefono senza errori né scorrimento orizzontale, modulo provato; pubblicata su tadamoo.com/alcore (noindex). Sorgenti in D:/Projects/alcore-redesign.

**Problemi futuri previsti e come pensiamo di risolverli**

- Rifatta solo la pagina principale: sottopagine, assistente in chat e lingue diverse dall'ungherese sono ancora quelli del sito originale.

### 120. Skill Jobster: CV, ricerca di lavoro, moduli e candidature automatiche (fatto)

3 dicembre, su tua richiesta: uno skill in E:/Projects/skills/jobster con quattro capacità (CV mirato con controllo dei dati, ricerca annunci locali e remoti con registro dei siti per paese, compilazione e registrazione sui moduli, catena completa con registro delle candidature e resoconto).

**Fatto e problemi risolti**

- 3 dicembre: SKILL.md, 5 guide, 4 sotto-skill (LinkedIn, Indeed, Glassdoor, siti aziendali), 6 script, registro iniziale di 117 siti in 51 paesi; 13 test degli script passati (controllo dei dati, Word e PDF, registro delle candidature, registro dei siti).
- 3 dicembre: lo skill usa i sotto-agenti per i lavori indipendenti; registro e invii dallo stesso account restano all'agente principale.

**Problemi futuri previsti e come pensiamo di risolverli**

- Non provato su siti veri né importato in TaDaMoo. I 117 siti del registro sono scritti a memoria e vanno verificati. LinkedIn, Indeed e Glassdoor vietano l'uso automatico: lo skill fa scegliere la persona tra solo ricerca, preparazione o invio automatico.
- In TaDaMoo spawn_subagent fa girare i sotto-agenti uno alla volta (blocco interno), anche con il motore a più slot: per il parallelo serve una modifica, da decidere.

### 123. «Hey Shan» diceva che nessun modello era caricato (fatto)

4 dicembre, tua segnalazione: il modello principale nel cloud era registrato come LM Studio e la voce non ci passava; ora passano anche LM Studio e vLLM.

**Fatto e problemi risolti**

- 4 dicembre: riprodotto sul server vero, corretto (commit 68e472e60), test passati.

**Problemi futuri previsti e come pensiamo di risolverli**

- Vale dopo un riavvio di TaDaMoo, che fai tu.

### 124. Servizi vocali: Avvia per l'avatar a richiesta, Riavvia per tutte (fatto)

4 dicembre, tua richiesta: il pannello dell'avatar in Modelli > Servizi vocali ha Avvia, Ferma e Riavvia.

**Fatto e problemi risolti**

- 4 dicembre: commit 09493f9fa, test della pagina passati.

**Problemi futuri previsti e come pensiamo di risolverli**

- Non provato cliccando: GPU occupata e browser che non rispondeva.

### 125. Settings: via le scritte «null» e l'importazione da callAPIcall (fatto)

4 dicembre, tue segnalazioni: «null» in Heavy jobs, Network and access e General; l'importazione da callAPIcall tolta.

**Fatto e problemi risolti**

- 4 dicembre: commit 13c5cd7a0 e 766204938, test passati.
- 4 dicembre: Qwen 3.8 Flash ora è di tipo Qwen; il tipo di un provider salvato si cambia dal suo modulo.

### 126. Unione con upstream Basalt per Qwen4-35B-A3B, con la sessione tecnica (fatto)

5 dicembre, tua decisione: motore di upstream (main 9c51e137b, con Qwen4-35B-A3B) più le nostre patch utili, server nostro. Tutte le nostre funzioni sono tornate con i loro test; trovato e corretto un difetto ereditato da upstream (stato che passava da una conversazione all'altra). Manca l'installazione, con te al PC.

**Fatto e problemi risolti**

- 5 dicembre: sul ramo merge/upstream-2026-12-05 il motore di upstream con sopra la restituzione del commit della VRAM su Windows e la sessione tecnica (--side-context: l'ultimo slot ha il suo contesto, le chiamate tecniche ci vanno senza aspettare la coda delle conversazioni).
- 5 dicembre: rimesse sul motore nuovo tutte le nostre funzioni perse nell'unione, ognuna con il suo test: --no-pdl, scelta e rilascio del proiettore, LoRA con i quantizzatori IQ, l'arbitro della VRAM con il KV elastico insieme a --vram-elastic, --no-vram-elastic, --ppl-write-base, pack_section, la provenienza dei valori di campionamento.
- 5 dicembre: la compilazione mette i programmi in bin solo se passano tutti i test senza GPU; il CMake si ferma se manca il test di una nostra funzione (BASALT_PLUS_FEATURE_TESTS, regola in AGENTS.md).
- 5 dicembre: corretto un difetto nostro di prima: dopo SLEEP il motore si riprendeva la VRAM da solo dopo 45 s.
- 5 dicembre: trovato con la prova di qualità un difetto ereditato da upstream: gli ultimi token della conversazione precedente entravano nella successiva (fino a 6 nat di differenza). Upstream l'ha già corretto (5fddcd974): preso. Test nuovo tests/live/carryover_gpu.py (quattro casi, compreso quello con le impostazioni di TaDaMoo).
- 5 dicembre: prese altre cinque correzioni di upstream per Qwen (immagini nelle finestre di verifica, indicizzatore, parcheggio su disco, calcoli del prompt indipendenti dalla larghezza del blocco).
- 5 dicembre: velocità (RTX 5090 a 600 W): lettura del prompt 5016 → 5433 token/s, risposta spec 2 94 → 103, spec 7 88 → 117.
- 5 dicembre: sessione tecnica provata dal vivo sul motore nuovo: chiamate tecniche in 0,3-0,7 s dallo slot laterale durante una risposta lunga.
- 6 dicembre: unione completata e pubblicata con la release 4.0 (valued-apparel).

**Decisioni e punti aperti**

- Da te: il via all'installazione con te al PC (spengo le sessioni di TaDaMoo, metto motore, gestore TaDaMooSupervisor, tray e app; la password di Windows la scrivi tu).
- Da te: la frase di chiusura al limite di ragionamento (upstream); il nostro piano per più schede contro il gpu-mode di upstream; le funzioni del server di upstream che non abbiamo preso.
- Da decidere: i sette flussi GitHub nuovi di upstream (annunci Discord, chiusura automatica delle issue, revisione della comunità).

**Problemi futuri previsti e come pensiamo di risolverli**

- Il motore che TaDaMoo usa adesso (quello della notte) ha il difetto dello stato che passa da una conversazione all'altra; si toglie con l'installazione.
- Il ciclo sugli strati e il nostro Qwen3.6 non tornano (tua decisione).

### 127. Scheda Modelli riordinata e niente «modello predefinito del server» (fatto)

6-7 dicembre, tue richieste: una sola fila di schede, Basalt+ in due colonne, Load grande in alto e Unload sotto, titoli arancioni; ogni funzione chiede al suo fornitore, un locale usa il modello caricato o carica quello del profilo predefinito.

**Fatto e problemi risolti**

- 7 dicembre: commit 808a23b30, 6c196fd0e, cf74c2df1; test passati; uscito con la 4.1.

### 128. Importata upstream Basalt 0.7.1 e corretto il blocco della KV a 4 bit (fatto)

7-8 dicembre, tua richiesta: unione sul ramo import/upstream-0.7.1 e poi in master; il motore nuovo si bloccava con KV q4_0/nvfp4 e drafter DFlash 2.

**Fatto e problemi risolti**

- 7 dicembre: ABBA a 600 W, heretic22 token identici e +2-5% in decodifica; Flash-Next KLD 0,006.
- 8 dicembre: causa trovata (commit anticipato del drafter di upstream 7e84cb351), corretta in 4e15b1fb5 e proposta a upstream come PR #1864.

### 129. Porte separate: 7233 il solo modello, 7232 l'agente per i programmi esterni (fatto)

7-8 dicembre, tua idea e tue scelte: una conversazione per programma (X-Session-Id o user), modalità automatica, solo la risposta finale; il modello è quello di Other programs; /v1/completions diretto al modello.

**Fatto e problemi risolti**

- 8 dicembre: commit 3966b4e8b, 2f30404fb, dd85eb652, 78227a597; il vecchio inoltro di Other programs tolto con i suoi test per tua decisione; uscito con la 4.1.

### 131. L'icona nel vassoio resta dopo Spegni (fatto)

7 dicembre, tua richiesta: Spegni ferma TaDaMoo e il motore ma non il gestore; l'icona resta con Accendi e il menu del modello.

**Fatto e problemi risolti**

- 7 dicembre: l'app avvia il programma dell'icona quando manca (28d908f50).

**Problemi futuri previsti e come pensiamo di risolverli**

- Non provato dal vivo cliccando.

### 132. Release 4.1 (valued-apparel) pubblicata (fatto)

8 dicembre, tua richiesta di full release: cinque pacchetti su GitHub, README e descrizione aggiornati.

**Fatto e problemi risolti**

- 8 dicembre: windows-v4.1 739 MB, windows-harness-v4.1 303 MB, android-v4.1 166 MB, linux-complete-v4.1 512 MB, server-linux-v4.1 33 MB (Latest).

### 134. Voce: livello di ragionamento, voci a tendina con play, voce per ogni lingua (fatto)

9 dicembre, tue richieste: il livello di ragionamento della voce subito sotto Brain; nelle Personalità motore e voce da elenchi con una frase di prova; in Voce per ogni lingua le voci del motore scelto, Piper dove il motore non parla la lingua, con ricerca.

**Fatto e problemi risolti**

- 9 dicembre: commit 44e51bf01 e d521f2701, test verdi, server e voce riavviati.
- 9 dicembre: Shan aveva due voci: senza avatar, se TaDaMoo non rispondeva in 5 s, e sempre con l'avatar, usciva if_sara di Kokoro. Ora vale sempre la voce della personalità, con l'ultima letta come riserva; attivo dal prossimo riavvio del servizio voce.
- 9 dicembre: «brrrr» mentre Shan parla: audio consegnato alle casse continuo; aggiunto il conteggio degli underflow della scheda (ST200, MME, 16 kHz su 44,1) con l'ora delle raffiche. Microfono VGM20 circa 10 volte sotto il normale, con noise gate: frasi spezzate e parole perse.

**Decisioni e punti aperti**

- 9 dicembre, tua richiesta: in half duplex ascoltare comunque e decidere se fermarsi, integrare o mettere in coda; da progettare (l'eco va riconosciuto confrontando le parole con quello che Shan dice).

**Problemi futuri previsti e come pensiamo di risolverli**

- Da provare dal vivo con la tua voce.

### 135. Esperimento: linguette a orecchietta, colonne, zoom, manuale (fatto)

9 dicembre, tua richiesta, su un ramo separato: un contenitore alla volta dietro linguette a orecchietta, i contenitori lunghi su più colonne, gli elenchi lunghi in riquadri che scorrono; lo zoom con Ctrl+rotella non taglia più le pagine; Conoscenza usa tutta la larghezza; manuale d'uso dal pulsante Aiuto.

**Fatto e problemi risolti**

- 9 dicembre: commit bd9f2f64d e 873bd9459; test del server verdi tranne quelli che falliscono anche su master.
- 9 dicembre: linguette rifatte dopo la tua prova: una sola fila per sotto-scheda, un contenitore alla volta a tutta larghezza, clic che non vanno più a vuoto; provate con clic veri su 35 pagine a 390, 1600 e 2560 pixel.
- 9 dicembre, revisione pesante: sotto-schede sopra e linguette sotto; Basalt+, Voice Service, Knowledge, Memorie e Connettori in cartelle per funzione; Scorciatoie nelle Impostazioni; Chat vocali in Voce e avatar; Ricerca web su colonne; Piani, Cron Jobs e Monitor come prima.
- 10 dicembre: ramo exp/card-tabs unito e uscito con la 4.2.

**Decisioni e punti aperti**

- Lo tieni o torniamo a master (git switch master)?

**Problemi futuri previsti e come pensiamo di risolverli**

- Manuale solo in italiano; screenshot dai tuoi dati (nomi di progetti, nessun valore sensibile).
- 9 dicembre, già così su master: Ricerca web bianca circa 4 s a ogni apertura (due porte locali chiuse controllate in fila, 2 s l'una su Windows, nessun «Caricamento»); Monitor > Sicurezza limitata a 960 pixel e fuori dalle linguette (classe diversa), registro alto circa 51.000 pixel.

### 138. Dettatura, appunti e voce come servizi separati (fatto)

9 dicembre, tua idea: il gestore accende e spegne uno per uno o insieme gli appunti intelligenti (processo minuscolo, sempre acceso), la dettatura (usa l'unico Whisper) e la voce di Shan (caricata solo con TaDaMoo acceso), anche a server spento.

**Fatto e problemi risolti**

- 9 dicembre: costruito. Appunti in un programma a sé, dettatura con il suo interruttore, voce della personalità e avatar scaricati quando TaDaMoo è spento; nel tray «Spegni TaDaMoo» e «Spegni tutto».

**Problemi futuri previsti e come pensiamo di risolverli**

- Whisper deve restare uno solo: due copie costerebbero circa 2 GB di VRAM in più.

### 139. Importazione di upstream Basalt 0.7.2 e riunificazione (fatto)

9 dicembre, tua decisione: importare tutto (anche le altre architetture) senza perdere le nostre funzioni, e spingere le PR che ci separano da upstream, prima di tutte la sessione tecnica.

**Fatto e problemi risolti**

- 9 dicembre: utili per noi Flash-Next con esperti in RAM che decodifica più veloce da solo (8-18%) e con 2-3 richieste (circa 10%), la lettura del prompt a blocchi di 8.192 righe mentre le altre conversazioni continuano, la cache delle conversazioni su disco senza fermare le altre, due correzioni di blocchi su Windows nel server (chiusura dei pipe, uscita del motore), gli strumenti non rigidi che non vanno più in loop di chiamate, la temperatura propria del ragionamento.
- 9 dicembre: prova di unione sul ramo di importazione: 29 file in conflitto (server, pagina web e dizionari, migrazione della configurazione, motore qwen4exp, convertitore, loader_test). Le PR #1591, #1608, #1611 e #1614 restano aperte; #1864 e #1505 unite.
- 9 dicembre: unione fatta sul ramo import/upstream-0.7.2 (29 conflitti), motore con tutte le architetture compilato, 170 test CPU passati, test del server 4826 passati con le correzioni.
- 9 dicembre: PR #1591, #1608, #1611 e #1614 aggiornate col main nuovo e caricate; per la #1614 scritta la prova che chiedeva il revisore (contatore degli sfratti di Windows), da provare su GPU.
- 9 dicembre: #1591 provata sul codice della PR (sessione tecnica: 239 token riletti invece di 20.665, primo token 0,09 s invece di 0,55; richieste ordinarie invariate), risultati pubblicati; #1614 corretta e provata su GPU, risposta al revisore; CI verde su tutte e quattro.
- 10 dicembre: router di upstream adottato con tutte le nostre funzioni; test CPU, server e pagine verdi, motore nuovo in bin; prova GPU con due modelli (A B A B) passata; uscito con la 4.2.

**Decisioni e punti aperti**

- Fatto il via: adozione del router di upstream come strato dei modelli Basalt (in corso).

**Problemi futuri previsti e come pensiamo di risolverli**

- Upstream ha tolto il prefisso qfn da file e tipi del motore qwen4exp: conflitti in più per le nostre modifiche e per le PR #1608 e #1611.
- La loro pagina web ha ora un selettore di lingua suo (spagnolo, russo): si scontra con i nostri dizionari.

### 140. Release 4.2 (valued-apparel) pubblicata (fatto)

10 dicembre, tua richiesta di full release: motore su Basalt 0.7.2, più modelli in un server, linguette a orecchietta, Connettori a gruppi, Scorciatoie; README e descrizione aggiornati.

**Fatto e problemi risolti**

- 10 dicembre: windows-v4.2 752 MB, windows-harness-v4.2 312 MB, android-v4.2 166 MB, linux-complete-v4.2 518 MB, server-linux-v4.2 36 MB (Latest).

### 145. Voce: restano tre motori per clonare, e scegli tu quale (fatto)

15 dicembre, tua richiesta: tolti Chatterbox e CosyVoice. Restano XTTS v2, Qwen3-TTS e ZONOS3-Mini. Nuova scheda «Clonare le voci» in Impostazioni > Voce.

**Fatto e problemi risolti**

- Cancellati motore, helper, voci del catalogo, ambiente nel manifest, requirements, testi e test dei due motori.
- Il campione di voce di un nuovo avatar usa il motore scelto (XTTS v2 finché non scegli); con ZONOS3-Mini la procedura guidata ne fa una voce sua.
- Se il motore scelto non è installato lo dice e non ne usa un altro. Suite voice: 2152 test passati.

**Decisioni e punti aperti**

- Sul disco restano, da cancellare solo se lo chiedi: l'ambiente cosyvoice (6,1 GB), i pesi cosyvoice-3 (5,1 GB) e chatterbox (3,0 GB).

**Problemi futuri previsti e come pensiamo di risolverli**

- Nessuna prova di una clonazione vera con ZONOS3-Mini dalla procedura guidata (solo test con motori finti).

### 147. Riscrittura dell'upstream in serve/ portata (fatto)

15 dicembre: Service, motore (process), router, metriche, rotte Kobold, openapi e intestazione dei modelli sono quelli dell'upstream con le nostre aggiunte a parte. I 102 test di serve che fallivano passano.

**Fatto e problemi risolti**

- Service e motore a mixin come l'upstream; le nostre aggiunte in service_tadamoo.py e process_tadamoo.py.
- Rotte aggiunte al handler: Kobold, /openapi.json, /docs, /redoc, /api/totals-reset, /api/pricing, /sleep per un modello.
- Cancellati handler_chat, handler_pages, handler_raw e il client wikibridge della voce; i tre cercatori di Python del RAG sono uno; lo spegnimento per inattività di MinIO e PostgreSQL è in un modulo solo.
- Suite di serve: 9 rossi su 4.757 nel giro lungo, tutti sistemati o dovuti al carico (le prove con browser passano da sole).

**Decisioni e punti aperti**

- Restano da decidere le funzioni dell'upstream che non abbiamo adottato: tabella delle opzioni (flags.toml), porta della pagina separata, politica delle immagini (rifiutata), controllo della RAM con messaggi, doctor: 36 file di prova nuovi che qui non ci sono.

**Problemi futuri previsti e come pensiamo di risolverli**

- Il servizio e il motore ora girano su codice portato: la prova vera su GPU (caricare un modello e rispondere) non è fatta.

### 148. TaDaMoo è anche un server A2A (fatto)

15 dicembre, tua richiesta, con la sessione TaDaJou: altri agenti mandano compiti a TaDaMoo (Agent Card, message:send, tasks, cancel, file) sulla porta 7232.

**Fatto e problemi risolti**

- Rete scelta nella GUI per chi chiama e per chi TaDaMoo chiama: questo PC, rete interna, Tailscale, tutti, elenco di indirizzi.
- Più chiavi, ognuna con un insieme di autorizzazioni (competenze, livello, regola sulle domande) da una lista o fatto sulla chiave; la chiave è facoltativa.
- Prova completa da TaDaJuu: ricerca breve completata in 30 s. Documento docs/a2a-server.md; 59 test.

**Decisioni e punti aperti**

- La chiave per TaDaJuu non è stata creata: il sistema ha bloccato il salvataggio di una credenziale in un file; la fa l'utente dalla GUI.

### 149. Schede dei motori vocali: lettura e clonazione (fatto)

15 dicembre, tua richiesta: Impostazioni > Voce ha «Voci di lettura» (una linguetta per motore) e «Clonare le voci»; ogni motore ha i suoi parametri e l'anteprima.

**Fatto e problemi risolti**

- Parametri veri di XTTS, Qwen3-TTS, Orpheus, Dia e Piper, e «leggi il testo a pezzi» per tutti, con anteprima di una frase.
- Voci clonate di XTTS e Qwen3: elenco con Ascolta, Rifai e Togli e modulo per un campione nuovo da file o microfono.
- Qwen3-TTS e Dia ora installati (mancavano pochi file piccoli) e provati con un parametro.
- Pagina di revisione con gli audio a pezzi spenti e accesi, per giudicare a orecchio: D:\scratch_envtest\voice_review\index.html.

**Decisioni e punti aperti**

- Da giudicare tu a orecchio se la lettura a pezzi migliora XTTS, Qwen3-TTS, Orpheus e Dia; di serie resta spenta.

### 150. Test dell'harness e funzioni dell'upstream sistemati (fatto)

15 dicembre: i 14 test falliti dell'harness e i nove file di test dell'upstream messi da parte ora passano.

**Fatto e problemi risolti**

- Il test del supervisore parlava con il supervisore vero (canale dal nome fisso) e fermava il server: ora usa un canale e un build propri.
- Test aggiornati alle scelte già prese (a Auto non si chiede nulla, il telefono non chiede, solo i plugin installati) e a Windows (UTF-8, percorsi).
- Portate: /api/monitor, /api/monitor/clear, 501 per le famiglie OpenAI non servite, n diverso da 1, max_tokens minore di -1, formati KV, CORS a elenco, origini fidate.

**Decisioni e punti aperti**

- Non portati, perché contraddicono scelte tue: limiti sul pensiero (budget), limiti dei campionatori, politica delle immagini; né la riscrittura di config, doctor e porta separata del web.

### 156. Smart Home: la telecamera Jooan è letta dal PC (fatto)

Il flusso video della telecamera (192.168.50.236) arriva al PC e se ne ricava un fotogramma, la registrazione con i secondi prima e il riconoscimento delle persone. Provato dal vivo il 22 dicembre con te che passavi sotto la telecamera.

### 157. Numeri di emergenza: tolto il divieto del servizio vocale (fatto)

Il servizio vocale rifiutava i numeri di emergenza per ogni origine (regola scritta il 9 novembre da una sessione di Claude). Ora vanno sempre chiamati, senza permesso; esiste l'origine «allarme» per la sorveglianza. Test riscritti, 143 passano.

### 158. Scheda Settings > Smart Home (fatto)

Telecamere (aggiungi, prova con un'immagine, cerca in rete), interruttori di sorveglianza e allarme, registrazione e invio, azioni dell'allarme (chiamata ai soccorsi con attesa del tuo sì, chiamata a te, sirena, frasi parlate). Notifiche e domande compaiono in Required actions.

### 164. Sorveglianza accesa per il viaggio, con invio dei filmati al server (fatto)

Dal 22 dicembre il PC osserva la telecamera e manda i filmati con movimento a root@100.84.121.75:/opt/camera/recordings; allarme non inserito, nessuna chiamata. Parte da sola all'accesso (attività di Windows). Provato l'invio di un filmato al server; un movimento vero registrato e inviato in un solo passaggio non è ancora stato visto.

### 167. Uso di browser e desktop rifatto, uguale per ogni sito e ogni programma (fatto)

25 dicembre. Il libro si pubblica sul KDP finto in 1 minuto e 20 secondi (il pomeriggio prima: oltre 2 ore). Gestionale web in 40 secondi, programma Windows in 30. Tutto dalla pagina o dalla finestra, senza errori.

**Fatto e problemi risolti**

- agent-browser mancava nella copia da cui gira l'app: ora il rilascio locale porta anche ciò che Git non porta.
- Il modello poteva aprire le pagine ma non cliccare: gli strumenti che servono insieme ora arrivano insieme.
- Le pagine lette arrivavano tagliate a metà: ora sono intere.
- Pulsanti fatti con semplici riquadri, icone senza parole e menu a tendina fatti a mano erano invisibili: ora sono numerati e si usano.
- Con la finestra coperta o ridotta a icona ogni clic costava 5 secondi e non arrivava: ora 0,4 secondi.
- In Windows un pulsante che apre un dialogo costava 7 secondi e bloccava il programma: corretto dentro agent-desktop.
- Dopo ogni gesto si dice solo cosa è cambiato; un modulo si compila in un colpo; le attese finiscono quando qualcosa cambia.
- Banco di prova con tre compiti diversi: `tests/hands/run.py`.

### 168. Chrome ridotto a icona, che ti chiama quando servi (fatto)

25 dicembre. Una finestra per ogni conversazione, ridotta a icona e veloce come in vista; si apre solo per ciò che può fare solo una persona, con domanda su PC e telefono, e riprende da sola.

**Fatto e problemi risolti**

- Prima due conversazioni si rubavano la stessa pagina.
- Le foto della pagina ora funzionano anche a finestra ridotta, senza lampi.
- Provato sull'app vera con una persona simulata.

**Decisioni e punti aperti**

- Da vedere con te: la notifica sul telefono.

### 170. KDP vero: «Vacanze all' Inferno» nella serie «novelle» (fatto)

25 dicembre: rimesso nella serie «novelle» come numero 1, con il tuo sì; Amazon ha accettato la modifica (fino a 72 ore).

**Decisioni e punti aperti**

- Copertina e manoscritto di Van Gogh restano allegati alla bozza finché non carichi i tuoi.

### 171. Elenchi lunghi letti per intero, su siti e programmi (fatto)

25 dicembre. TaDaMoo scorre e gira le pagine da solo, conta le righe e dice se l'elenco è completo; il controllo umano lo lascia sempre alla persona.

**Fatto e problemi risolti**

- Una finestra Windows con 243 righe si legge in meno di un secondo invece di 9, pulsanti compresi.
- Una tabella web da 1000 righe e una cartella da 400 file lette per intero.
- I pulsanti uguali dicono a quale riga appartengono.
- Cinque prove diverse col modello vero, tutte riuscite.

### 172. App Android: il dettato non fa più crashare e si comporta come ci si aspetta (fatto)

28-29 dicembre. Installata sul Samsung S25 Ultra sopra la 5.4 (resta numerata 5.4.0: non c'è una release Android 5.5 o 5.6).

**Fatto e problemi risolti**

- Il crash del dettato: gli eventi del riconoscitore Nano arrivavano da un altro filo e il canale di Flutter accetta solo il principale; ora li riporta lì e non si rompe se lo annulli. Corretto leggendo il codice, non provato sul telefono.
- Dopo l'invio il testo precedente tornava nella casella: ora la casella si svuota e le parole già inviate non vengono più riscritte.
- Dopo l'invio il microfono restava acceso: ora, con un tocco, si spegne da solo.
- Tocco lungo di 1,5 secondi sul microfono: resta in ascolto anche dopo ogni invio (compare un simbolo d'infinito).
- Mentre si parla la casella scorre e mostra la fine del testo.
- Quattro prove nuove (invio, tocco lungo, parole già inviate, scorrimento); la parte del riconoscitore ha due prove nuove.

**Problemi futuri previsti e come pensiamo di risolverli**

- Non ancora provato dal vivo sul telefono: se ancora crasha serve il logcat.
- Due prove di layout di personal_engine_test falliscono (testo del selettore del motore personale): non dipendono da questo lavoro.

### 175. Lezioni locali e globali, guai che il programma vede da solo, correzione con il tuo sì (fatto)

29 dicembre. Il programma riconosce uno strumento che rifiuta di continuo o un giro in tondo, cerca la causa, prova la soluzione e la scrive in una lezione; un difetto suo diventa una proposta di correzione che aspetta il tuo sì.

**Fatto e problemi risolti**

- Ogni lezione è locale (resta con la conversazione) o globale (vale ovunque), scelta dal codice; una lezione deve dire come si risolve.
- Uno strumento che fallisce porta con sé le lezioni su di lui.
- Un processo a parte, dopo il compito: causa, prova della soluzione, lezione con il rimedio; se il difetto è del programma parte lo studio della correzione.
- Accettata la correzione di un difetto trovato dal programma: ramo nella copia, prove, commit e rilascio locale.
- L'interruttore dei limiti è acceso di default e la scelta di spegnerlo resta.
- Corretti due difetti veri: zip rifiutati dal controllo dei file e cron_update che non accettava nessun campo.

**Problemi futuri previsti e come pensiamo di risolverli**

- Il processo che cerca la soluzione usa il modello laterale: la qualità della diagnosi dipende da lui.
- Non provato dal vivo sull'app: serve un rilascio locale.

### 176. Upstream v0.12.0 importato, prefill di Muse e cache KV per modello (fatto)

30 dicembre. Importati i 541 commit di upstream (Qwen4, Muse, Mistral 5 Nano, Hy4 flash, DeepSeek, Gemma 4, Inkling, ERNIE, GLM) tenendo le nostre funzioni; commit locale ddb8d6c37, nessun push. Release locale fatta e Muse caricato dall'app.

**Fatto e problemi risolti**

- Motore compilato, 295 test CPU su 295 passati; corretti lo slot singolo scambiato per slot laterale, la scelta degli algoritmi del prefill e il margine dell'arbitro VRAM.
- Il caricamento di Muse falliva per `prefill auto` (flag che il motore Muse rifiuta) e per un piano gonfiato di 4 GiB: la ricarica ora scarta i flag non accettati e il piano conta il prefill solo per Qwen4.
- Il Caricamento offre `fp8` e mostra solo i formati KV del modello; per i modelli non Qwen i byte della cache li dà il motore (`--gpu-plan`). Provato su Muse, non su Gemma 4, Hy4 flash, Inkling, ERNIE, Mistral 5 Nano e DeepSeek (nessun loro file sul PC).
- I due commit di TaDaMoo nella copia dell'harness (outbox e a2a) sono ora nel repository di sviluppo (a7a9e4664, c7fac21bb); spiegazione dell'outbox in `docs/outbox.md`.
- `prefill_native_bf16_test`: un operando non allineato a 16 byte faceva dire «non supportato» a cuBLASLt; ora quel prodotto va a `cublasGemmEx` e lo dice una volta. `qsa_prompt_union_parity`: i dati del test erano generati con distribuzioni della libreria standard che danno valori diversi su Windows e su Linux; ora vengono dal generatore grezzo e le 14 prove passano (peggiore 0,00438 su 0,00498).
- Test Muse con pacco: `-DBASALT_MUSEGLIMMER_PACK=file`, saltati se manca. Con il Muse Heretic passano 7 su 8; `museglimmer_draft` confronta con le uscite del riferimento di Meta e non può combaciare con un pacco rifinito.
- Qwen4 caricato dall'app con lo slot laterale acceso e riportato a `spec 7` dopo la prova; la configurazione in uso ora è quella del profilo Machine Default fino al prossimo riavvio.

**Problemi futuri previsti e come pensiamo di risolverli**

- Il resto del piano di memoria (buffer, drafter) resta tarato su Qwen: per Muse stima ancora circa 22,9 GiB contro circa 20 misurati.

### 177. Qwen4: 1150 token/s riferiti da un utente, misurati da noi 1037 con testo di codice (fatto)

30 dicembre. Misurato Qwen4 heretic22 su questo PC (RTX 5090, nvfp4, `spec` da 0 a 8). Il numero online è plausibile e non dipende dalla RAM né da un valore sbagliato: con testo di codice e il drafter si arriva a 1037 token/s, con prosa a 657, senza drafter 413.

**Fatto e problemi risolti**

- `spec` 0 e 1: 413 token/s (nessuna bozza). `spec` 2: 642 prosa, 906 codice. `spec` 3: 649 e 929. `spec` 4: 651 e 985. `spec` 5: 658 e 1011. `spec` 6, 7 e 8: 657 e 1037 (uguali: oltre 6 non cambia nulla).
- Il profilo con `spec 7` è già il migliore; l'accettazione delle bozze è 54% sulla prosa e 70% sul codice.

**Problemi futuri previsti e come pensiamo di risolverli**

- Una sola macchina e due testi di 400 token, tre ripetizioni ciascuno; la velocità dipende molto da quanto il testo è ripetitivo.

### 178. Outbox: da abbozzo a casella vera (fatto)

Fatto il 31 dicembre nella Fase 1. L'Outbox è una casella vera: un archivio al posto del file unico, un destinatario per ogni messaggio, ogni agente vede solo i propri, si sa chi ha letto cosa. Il modello la conosce e ha due strumenti (lasciare, leggere); un agente che si collega riceve subito una spiegazione breve con gli esempi. C'è una pagina in Impostazioni > Rete, vista in un browser vero su telefono e desktop, nelle due lingue.

**Fatto e problemi risolti**

- Un file danneggiato non fa più perdere i messaggi.
- Destinatari, letti e non letti, risposte legate al messaggio.
- Pagina, strumenti e guida per gli agenti, con i test.

### 179. Sessione tecnica: misure sul motore vero e confronto con una sessione che scorre (fatto)

30 dicembre. Su Qwen4 con lo slot laterale acceso: le chiamate isolate leggono ognuna il proprio prompt (riuso zero, circa 100-160 ms per 800-1400 token); una sessione che scorre riusa tutta la storia ma legge gli stessi token nuovi, quindi non risparmia nulla; riempito lo slot (31.744) il motore non fa scorrere niente e manda la chiamata a uno slot normale.

**Fatto e problemi risolti**

- Chiamate isolate: 6 usi alternati e 5 dello stesso uso, nessun riuso; lettura 100-330 ms.
- Sessione che scorre: riuso del 100% della storia fino a 31,5k token, lettura sempre dei soli token nuovi (circa 100 ms anche a 30k).
- Compito di classificazione a 32 voci: chiare 100% in entrambe; sulle 16 dubbie le due modalità concordano 8 volte su 16 e la sessione che scorre risponde SI 21 volte contro 13.
- A slot pieno la chiamata da 32.583 token è stata servita da uno slot normale (775 ms): lo slot di una conversazione sarebbe stato sporcato.

**Decisioni e punti aperti**

- Tenere le chiamate isolate (consigliato dalle misure) o far scorrere la sessione: decide la persona.

**Problemi futuri previsti e come pensiamo di risolverli**

- Un solo modello, un solo compito, temperatura 0: la misura sulla distorsione va ripetuta su altri compiti prima di fidarsene.

### 180. Connettori: difetti del tab trovati installando da GitHub, corretti (fatto)

30 dicembre. Corretti i difetti trovati provando decepticon dal tab (commit 01bed10f7), con i test.

**Fatto e problemi risolti**

- Il provider GitHub elenca fino a 600 skill (prima 30 su 333) e legge il file solo delle prime 30 per la descrizione.
- Un pacchetto è un «server MCP» solo se nome, descrizione o parole chiave dicono MCP o dipende da una libreria di server MCP: il client TUI e l'SDK non lo sono più.
- Quanto installato da un provider non compare più tra le cose da installare.
- Le voci non installate non hanno più il pulsante «Spegni».
- L'installazione e la rimozione restano armate 10 secondi invece di 4.
- La finestra di configurazione dice «connettore», non «server».

**Problemi futuri previsti e come pensiamo di risolverli**

- Il contenuto di una skill (per esempio l'uso di git worktree) resta dati del runtime: nessun blocco nel harness, deciso da te.

### 182. NVFP4 per la cache KV di Mistral 5 Nano (fatto)

30 dicembre. `--kv nvfp4` per Mistral 5 Nano (commit 5ede3b7f0): la riga della cache passa da 528 a 288 byte (E2M1 con una scala E4M3 ogni 16 valori, come la KV NVFP4 di Muse). Prova di parità: il registro equivale byte per byte a un quantizzatore semplice sul processore, e l'attenzione dà gli stessi bit di una cache BF16 con gli stessi valori. Micro-prova (RTX 5090, 600 W): 21,1 us contro 19,8 di fp8 con 1 riga, 87,9 contro 90,2 sulle righe intere.

**Fatto e problemi risolti**

- Riga da 288 byte, quantizzatore e attenzione, flag e piano di memoria, test di parità e micro-prova, pagina di precisione.

**Decisioni e punti aperti**

- Da quale partire; nessun file di questi modelli è su questo PC, quindi la qualità (PPL/KLD) non si può misurare.

**Problemi futuri previsti e come pensiamo di risolverli**

- Qualità non misurata (PPL/KLD contro Q8_0) e nessuna prova servita: non c'è il file di Mistral 5 su questo PC.
- Il test `mistral5_sdsa_parity` ha il caso fp8 a 8 teste a 3,07e-2 contro il suo limite di 3e-2: percorso che non ho toccato, non ho verificato se falliva già prima.

### 186. Riserva di celle per la sessione tecnica nei modelli a pool (fatto)

30 dicembre, tua risposta: nei modelli con KV a pool una piccola riserva garantisce che la sessione tecnica non faccia mai parcheggiare una conversazione. 31 dicembre notte, fatto: il pool KV tiene da parte le pagine del contesto della sessione tecnica (`KvPool::add_reserve`); le altre sessioni vedono il pool meno la riserva, la sessione tecnica lo vede tutto, e quello che restituisce torna alla riserva. Scritto per tutti i modelli a pool: Muse, Mistral 5, Inkling 2, Gemma 4, DeepSeek 4.1, Hy4-flash e i modelli densi; il motore avvisa la sessione dello slot laterale all'avvio (`ModelSession::set_side`). ERNIE e Qwen4 hanno una memoria propria e non sono toccati. Provato: test CPU del pool (`kv_pool_test`), test GPU di `PooledKv` con riserva (`elastic_array_test`), e sul motore vero con Muse Uncensored lo slot laterale (4 passi su 4, chiamate di 0,15 s accanto a una risposta di 3,3 s) e tre slot insieme (4 su 4). NON provato il caso del pool pieno su un modello vero: con la VRAM libera di questo PC il pool di Muse copre tutti gli slot per intero, quindi la riserva non entra mai in gioco; gli altri modelli a pool non hanno un pacco qui.

**Fatto e problemi risolti**

- La sessione tecnica non può più far parcheggiare una conversazione per mancanza di celle nel pool.

**Problemi futuri previsti e come pensiamo di risolverli**

- Provata solo la parte che non cambia il comportamento a pool non pieno (Muse) e la logica del pool nei test; gli altri sei modelli a pool compilano ma non sono provati su un pacco.

### 187. `--spec` scelto dalla calibrazione del Loader per ogni modello (fatto)

30 dicembre, tua risposta: la calibrazione del Loader sceglie `--spec` per modello (su Muse 16 batte 8 di circa il 27%, su Qwen4 il migliore è 7). 31 dicembre, fatto: la misura del wizard prova le finestre del drafter del modello (loader.spec_windows: MTP 5/7/8, DFlash 2 4/8/16), il piano conta la memoria del drafter DFlash 2 (misurata su Muse con il motore vero: 2044 MiB a spec 8 e 2130 a spec 16, uguali a 131072 e 262144 di contesto), il limite di `--spec` è 16, test aggiornati.

### 188. Embedding del RAG caricato direttamente da Basalt (senza LM Studio) (fatto)

30 dicembre, tua idea: usare il modello di embedding dentro Basalt, così il RAG non dipende da LM Studio. Primo passo dell'ambito di rm181. 31 dicembre, VERIFICA: il RAG non usa LM Studio. Gli embedding (Qwen3-Embedding-4B) e il reranker (Qwen3-Reranker-4B), in bf16, girano in un processo Python con torch (`tadamoo/rag/embed_worker.py`, ambiente `docling-gpu`) che prende la GPU in prestito dal broker; senza GPU gira su CPU e lentamente. Il motore Basalt non ha un percorso per gli embedding: nessuna rotta `/v1/embeddings`, nessuna pooling dell'ultimo token, nessuna architettura Qwen3 denso semplice. Portare embedding e reranker dentro Basalt vuol dire: una nuova architettura di motore (Qwen3 denso, 36 strati, attenzione GQA) con pooling dell'ultimo token e il punteggio sì/no del reranker, una rotta `/v1/embeddings` e il collegamento nel RAG al posto del processo Python; più i test di parità contro il modello di riferimento. La domanda a te è se lo vuoi. 31 dicembre, TUA DECISIONE: il RAG potrà usare sia il processo Python separato (com'è oggi, resta) sia il motore Basalt, a scelta della persona. Ambito: (1) nel motore, un'architettura Qwen3 densa semplice (il motore non ne ha una: le più vicine sono Muse e Gemma 4) con il pooling dell'ultimo token per gli embedding e il punteggio sì/no per il reranker; (2) una rotta `/v1/embeddings` e una per il reranker; (3) nel RAG una scelta «motore dell'embedding: processo Python o Basalt» in Impostazioni, con la stessa indicizzazione (`VERSION` di `embed_client.py`) per non rifare i vettori; (4) test di parità del motore contro il processo Python sui modelli Qwen3-Embedding-4B e Qwen3-Reranker-4B (stessi vettori entro la tolleranza del tipo di numero) e microbench; (5) conversione dei quattro modelli in .basalt (4B e 0,6B, embedding e reranker). Nessun passo viene rimandato: va fatto tutto. 31 dicembre notte, fatto: `bin/basalt-embed` (stesso protocollo di `embed_worker.py`) esegue i modelli Qwen3 convertiti in pacchi `qwen3dense` (`convert.py --checkpoint`, `--verify`), con kernel propri (norma, rotazione, attenzione causale per sequenza, SwiGLU) e cuBLAS bf16; impostazione `embed_engine` (Python o motore Basalt) nella pagina della conoscenza, solo GPU, testi normalizzati NFC dal client. Contro il worker Python sugli stessi testi: coseno minimo 0,9997 (0,6B e 4B), punteggi del reranker entro 0,0014 e 0,0039, stesso miglior passaggio; 12 passaggi in 0,25-0,28 s contro 17 e 8,4 s. Test: `embed_worker`, `embed_ops_parity` (GPU), tokenizzatore Qwen3, 6 test Python, `tests/live/embed_parity.py`.

**Fatto e problemi risolti**

- Il RAG può scegliere il motore Basalt accanto al processo Python.

**Decisioni e punti aperti**

- Il processo Python resta una scelta possibile accanto al motore Basalt (31/12).

**Problemi futuri previsti e come pensiamo di risolverli**

- Va verificato quale modello di embedding usa oggi il RAG e se Basalt ha già un percorso per gli embedding.

### 189. Tasto di copia della chat: pagine fuori da localhost e Android (fatto)

30 dicembre, tua segnalazione. Sul PC, nella chat dell'agente su localhost, il tasto copia funziona (provato con un clic vero, anche su una risposta da 470.000 caratteri). Mancava nella chat semplice: usava solo `navigator.clipboard`, che non esiste quando la pagina è aperta con un indirizzo di rete in http (il browser del telefono via Tailscale, un PC remoto) e dava «Copy failed». Ora c'è una sola funzione `copyText` (in `chat.js`) con l'alternativa della casella di testo nascosta, usata anche dalla chat dell'agente. Android: il tasto non gestiva gli errori, quindi se il telefono rifiutava il testo non succedeva nulla e non si vedeva niente; ora dice «Non sono riuscito a copiare (N caratteri): motivo».

**Fatto e problemi risolti**

- Chat semplice e chat dell'agente copiano con la stessa funzione, con l'alternativa se manca l'API degli appunti.
- Test con node su un browser finto (7 casi) e test di widget Android (3 casi).

**Problemi futuri previsti e come pensiamo di risolverli**

- Non ho potuto provare il telefono: nessun dispositivo collegato. Se il problema sul telefono era un altro (non il limite di dimensione degli appunti di Android, che qui non ho misurato), il messaggio nuovo ne mostrerà il motivo.
- L'APK va ricompilato e installato per avere la correzione; la pagina web si aggiorna con la release locale.

### 190. Rossi dei test da chiudere (sdsa fp8, console, metadati, Android) e dove nascono Outbox e A2A (fatto)

30 dicembre, tua richiesta: nessun rosso lasciato così. Trovato e verificato: (1) `mistral5_sdsa_parity`, caso fp8 con 8 teste: 3,07e-2 contro il limite 3e-2; c'era già prima del mio commit di oggi (stesso valore sul commit prima). Kernel e limite sono di upstream (commit cb11fb6ab). Il caso passa dal kernel FP8 a tensor core, che moltiplica i pesi per la scala di valore di ogni chiave prima di arrotondarli a e4m3 a due termini: il test di stress mette scale di V su tre ordini di grandezza. Causa dedotta dal codice, non provata con una modifica. (2) `serve/tests/test_console_logs.py` e gli altri test della console di upstream cercano `serve/web/console-kit.js` e `console-panes.js`, che il nostro `app.js` monolitico non ha: è la perdita che AGENTS.md vuole visibile. (3) `tools/test_model_metadata.py::test_context_and_pack_follow_the_docs`: KeyError 'qwen38-flash-next.md' nelle righe del README. (4) Android `personal_engine_test.dart` (2 casi a testo 2x): falliscono uguale senza la mia modifica della chat. Outbox e A2A: l'A2A (3 commit, 15-24 dicembre) è stato fatto direttamente nel repository di sviluppo; l'Outbox (25 e 28 dicembre) è stato scritto nella copia di auto-sviluppo direttamente su master, senza proposta, senza righe `Self-*` e con il registro delle capacità vuoto in entrambi i repository; il 30 dicembre alle 13:03 l'ho ricopiato nello sviluppo (hash diversi, stesso contenuto). Chiuso il 30-31 dicembre: vedi i punti risolti. 31 dicembre sera: colonne dei Connettori chiuse. Il layout ricordava la colonna di ogni blocco per nome; ora il nome ignora il conteggio, un blocco nuovo eredita la colonna del blocco dello stesso tipo o dello stesso posto, ogni sotto-scheda dei Connettori ha la sua memoria e una scelta fatta in qualunque punto della scheda fissa le colonne. Prova nel browser vero: colonne, schede e pagine web, 91 test passati.

**Fatto e problemi risolti**

- sdsa fp8: causa vera trovata con un esperimento (l'errore scala con l'ampiezza delle chiavi anomale: x5 0,55%, x15 3,07%, x30 6,3%): la precisione della query a due termini e4m3 moltiplicata da punteggi grandi. La mia prima ipotesi (pesi P per la scala di V) era sbagliata. Kernel invariato (kernel di upstream, e per una modifica numerica serve PPL/KLD che qui non si misura: nessun pacco Mistral 5); limite del test da 3e-2 a 4e-2 con la causa scritta. Il test passa.
- Console: il test dei log di upstream sostituito con uno che gira sul nostro app.js (interroga api/logs); passa insieme agli altri tre test della console.
- Metadati dei modelli: il test legge la tabella in README.technical.md; la riga di DeepSeek era rimasta al pack 1017, ora 1214 come guida, indice e models.json.
- Android: i due casi di personal_engine_test aspettavano il vecchio testo («Settings > Voice»), l'app dice «Voice and avatar > Avatar»: allineato il test; 30 passano.
- Controllo dei file classificati: aggiunto .jsonl ai dati (il file model-test/tuning/results.jsonl è mio di ieri).
- Colonne dei Connettori: il layout ricordava la colonna di ogni blocco per nome, e il titolo ha un conteggio «(N)» che cambia con il filtro; ora il nome ignora il conteggio finale (cardtabs.js). La verifica nel browser vero passa su tutte le sotto-schede a 1280 px; la prova completa a 800, 1280 e 1920 è in corso.

**Decisioni e punti aperti**

- Tua risposta: correggere il codice dove è sbagliato, il test dove non aderisce alla nostra implementazione; per sdsa «la cosa più corretta e con i migliori risultati in runtime».

### 191. Revisione di Outbox e di A2A (fatto)

30 dicembre, tua richiesta: rivedere l'Outbox e l'A2A. Punti noti da guardare: l'Outbox non ha uno strumento dell'agente (si usa `run_code` con POST /api/outbox) e il suo lavoro esiste due volte nella storia (copia di auto-sviluppo e sviluppo, hash diversi); l'A2A in memoria perde i task al riavvio del server (la sessione MUSE ha già scritto un disegno: `a2a-evoluzione-disegno.md`, sei domande per te, task `t-3bd5eb`); il lavoro nuovo va fatto nella coppia copia + sviluppo (repository del harness) e passare dalla catena. Nel registro delle capacità ci sono ora le voci `a2a` e `outbox`. 31 dicembre notte, revisione fatta. Corretto senza decisioni: un file danneggiato (Outbox e chiavi A2A) non si perde più ma viene tenuto come `.damaged-ORA` e il log lo dice (prima l'Outbox perdeva ogni messaggio in silenzio); le chiavi A2A si scrivono intere (file temporaneo + sostituzione); il deposito taglia testo e mittente anche se chiamato da altro codice; test dell'Outbox che mancavano (`tests/test_outbox.py`, 11). Restano scelte tue: destinatario per messaggio e chiavi che vedono solo i propri; pulizia dei messaggi letti e «solo i nuovi / al massimo N»; `count` senza chiave anche sul telefono; uno strumento dell'agente per lasciare un messaggio e una pagina che li mostri; l'A2A che non perde i task al riavvio (il disegno MUSE ha sei domande per te). Aggiornamento del 31 dicembre: le scelte rimaste sono state realizzate nella Fase 1 (rm178 e rm194).

**Decisioni e punti aperti**

- Outbox: destinatario e chiavi per proprietario, pulizia, parametri di lettura, `count` senza chiave, strumento dell'agente e pagina (rm178).
- A2A: persistenza dei task al riavvio (disegno `a2a-evoluzione-disegno.md`, task `t-3bd5eb`).

### 192. Prove pubbliche di Niceley (89 compiti): da usare come test automatico dei nostri modelli (fatto)

31 dicembre, tua segnalazione: niceley.ai/benchmarks (letta come dati, nulla eseguito). È una serie di 13 prove su RTX 5090 e 4080 con Basalt 0.10, Strata, llama.cpp: la suite ha 86 compiti brevi più 3 ricerche in log lunghi, a temperatura 0, con scorer offline in Python e risposte salvate; i pacchetti si scaricano (tutto 15,7 MB; Parti 10-13 hanno scorer e risposte). Spunti per noi: (1) la suite come regressione automatica su Muse, Qwen4, Nemotron, Hy-MT3 dopo i cambi al motore (richiede il tuo sì allo scarico); (2) Muse Glimmer 1.5 sceglie lo strumento giusto 24 volte su 24 ma aggiunge testo e rompe il formato (0/24 con il controllo stretto su tre motori): va verificato che il nostro dialetto Muse tolleri il testo attorno alla chiamata; (3) un utente chiede Glimmer con e senza DFlash 2 e un altro i parametri consigliati dall'autore (campionatore, template, parser): i nostri dati sul drafter (accettazione per `--spec`) sono la risposta; (4) con tutti gli esperti su GPU Qwen4 passa da 773 s a 123 s sugli stessi 89 compiti: vale per i pacchi che non stanno in VRAM (Hy-MT3 Q8 30 GB, Nemotron Super 62 GB, Flash-Next 94 GB), per cui il Loader può dire quanto si perde e che dimensione entrerebbe. CORREZIONE del 31 dicembre: i nostri Qwen4 NON sono più grandi dei suoi. Il file è 32,02 GiB ma 10,73 GiB sono la tabella degli embedding per strato (PLE, IQ4_NL), che non va mai in VRAM (`engine.ple-io direct`); gli esperti sono 16,88 GiB e il piano del Loader per 232.000 di contesto (KV int8, `--spec` 7) dà 27 GiB di VRAM con tutti gli esperti residenti e nessun problema. La «tabella di ricerca in RAM» della sua pagina è con ogni probabilità lo stesso PLE: il nostro motore la tiene già fuori dalla GPU, quindi lì non c'è nulla da cambiare; (5) la cache di conversazione di Basalt dà -18,8% sul tempo ma rallenta del 36% i prompt brevi nuovi (127,5 contro 173 ms): da misurare anche sul nostro parcheggio degli slot; (6) con 20 client Basalt dà 2.689 tok/s in totale su Qwen4 NVFP4: riferimento per i nostri multi-slot; (7) un motore concorrente applica a un modello Nemotron un mix di 2,92 bit per peso degli esperti e fa 89/89 in 3 minuti: conferma l'interesse dei nostri pacchi a quantizzazione mista (rm183); senza forzare il formato di quattro chiamate a strumento e tre schemi (il nostro motore ha la grammatica); (8) la prova dell'inventario (378 record, due azzeramenti di chat, 12 passi) serve a provare le nostre sintesi e la compattazione.

**Decisioni e punti aperti**

- 31/12, tua decisione: NON si scaricano le suite di Niceley. Resta la lettura della pagina e gli spunti qui sopra; l'avviso del Loader (rm193) è fatto.

**Problemi futuri previsti e come pensiamo di risolverli**

- Pagina di terzi: i numeri sono suoi, non misurati da noi.

### 193. Avviso del Loader sui pacchi i cui esperti non entrano tutti in VRAM (fatto)

31 dicembre, tua richiesta («molto importante»). Il Loader ora mostra, con il piano, un avviso rosso quando gli esperti non stanno tutti nella scheda: la quota che ci sta, quanta VRAM in più servirebbe per tutti e la dimensione massima degli esperti di un pacco che entrerebbe. La velocità appare solo se il modello ha una calibrazione sua: prima la stima partiva dai numeri di un altro modello (su Hy-MT3 dava 242 tok/s contro circa 3 misurati a mano), quindi senza calibrazione non si scrive nessun numero. Sui pacchi veri con 29 GiB liberi: Qwen4 nessun avviso (27 GiB, tutti gli esperti); Hy-MT3 Q8 77% (servono 6,4 GiB in più); Nemotron Super 37% (36,2 GiB in più); Qwen3.8 Flash-Next 25% (45,9 GiB in più).

**Fatto e problemi risolti**

- `loader.experts_warning`, usata da `/api/loader`; testi in inglese e italiano; tre test nuovi e il file golden aggiornato.

**Problemi futuri previsti e come pensiamo di risolverli**

- Non visto sulla pagina nel browser: il testo passa dalla stessa riga degli altri avvisi della memoria (`rsv-warn`).

### 194. Fase 1: chiudere la distanza fra ciò che ti aspetti e ciò che c'è (fatto)

Fatta e installata il 31 dicembre. Undici lavori: cancellare vuol dire cancellare; A2A che non perde i task; Outbox; memoria breve di tre settimane con passaggio alla lunga; diario; una modifica a sé stesso che entra in uso con un riavvio e torna indietro se non parte; lezioni contate; controllo di fine lavoro che legge i risultati (38 casi, nessun errore; prima 10); consumi con un nome; file di stato interi; test. Rapporto in `docs/programme/phase1-report.md`. La Fase 2 si apre quando accetti il rapporto.

**Fatto e problemi risolti**

- La sessione tecnica rifiutava dal 30 novembre ogni chiamata senza lunghezza dichiarata: controllo di fine lavoro e note non partivano.
- Lo script di avvio impiegava 49 secondi, ora 4.

**Decisioni e punti aperti**

- Le 218 conversazioni vecchie, non più in elenco ma ancora ricercabili: lasciate come sono finché non decidi.
- Gli scambi a voce con risposta diretta non restano salvati: li vuoi nel diario e nella ricerca?

**Problemi futuri previsti e come pensiamo di risolverli**

- Le telefonate vere non sono state provate: 22 su 30 di quelle di metà dicembre finirono senza conversazione.

### 195. Hy-MT3: esperti in Q6_K, Q5_K o Q4_K dal BF16 (fatto)

31 dicembre, tua richiesta. `convert.py --checkpoint ... --experts-type q6_k|q5_k|q4_k` scrive gli esperti instradati (gate, up, down) nel tipo scelto, arrotondati una sola volta dai pesi BF16; il resto resta Q8_0. Il Q4_K è un porting bit per bit del riferimento ggml (test nuovo). Pacchi fatti: Q6_K 23,6 GiB, Q5_K 20,1 GiB, Q4_K 16,8 GiB (il Q8_0 è 30 GiB), su D:/Modelli/hymt3-packs. Misurati con `tools/ppl_gate.py --architecture hyv3` (nuova scelta: il pacco non accetta --spec) su 20 blocchi di wikitext-2 contro il Q8_0, RTX 5090 a 600 W: PPL 13,03 / 13,01 / 13,44 (riferimento 13,02), KLD 0,031 / 0,039 / 0,082 (il Q8_0 rimisurato contro sé stesso: 0,020), top-1 95,6 / 94,1 / 92,3%. Decode 73-74 tok/s per tutti i tipi; prompt da 1000 token 1,9-2,1 s contro 2,8 s del Q8_0. Versione che avevamo già: Hy-MT3-30B-A3B-Q8_0.basalt, 30 GiB.

**Fatto e problemi risolti**

- Opzione `--experts-type` nel convertitore, con test.
- Pagine `docs/models/hy-mt3.md` e `docs/precision/hy-mt3.md` aggiornate con le misure.

**Decisioni e punti aperti**

- Quale pacco tenere come profilo di traduzione: il Q5_K (20 GiB) perde poco dal Q8_0 e libera 10 GiB di VRAM; il Q4_K perde di più. Non ho cambiato nessun profilo.

**Problemi futuri previsti e come pensiamo di risolverli**

- Il confronto è con il Q8_0 e su wikitext, non con il BF16 e non su testi da traduzione.
- Le velocità del gate variano da 2 a 3 volte a macchina occupata; quelle date sono della generazione singola.

### 197. Note delle conversazioni cancellate, e il sì prima di cambiare TaDaMoo (fatto)

Impostazioni, Memorie, «Quando cancelli una conversazione»: chiedimelo ogni volta, tieni le note (di partenza), cancella anche le note. Le 218 conversazioni vecchie fuori elenco sono state cancellate dalla ricerca. A livello auto TaDaMoo chiede prima di modificare il proprio codice e prima di installare la modifica, anche quando il modello agisce direttamente sui file. Gli scambi a voce diretti non si salvano.

**Fatto e problemi risolti**

- Le note restano di norma quando cancelli una conversazione, e a livello auto nessuna modifica al codice di TaDaMoo parte senza il tuo sì.

**Decisioni e punti aperti**

- Tue, 31 dicembre: note tenute di partenza; ricerca ripulita dalle 218 conversazioni; niente salvataggio della voce; permesso prima di fare e di installare.

**Problemi futuri previsti e come pensiamo di risolverli**

- Il controllo riconosce file e comandi che toccano la cartella di TaDaMoo: un programma scritto altrove e poi lanciato può sfuggirgli.

## Altri task da fare, senza riavviare TaDaMoo

### 32. Risposte più lunghe (in attesa)

In attesa (23 novembre): l'utente vuole provare a farlo con una LoRA; ci si pensa più avanti.

**Fatto e problemi risolti**

- Valutato il testo di Gemini: diagnosi plausibile, numeri non misurati; l'ID del token di fine è sbagliato per questo modello (qui 248044/248046).

**Decisioni e punti aperti**

- Prima: `end_turn_bias` negativo (già nel pannello Chat) con un limite alto e le continuazioni automatiche.
- Poi: una rampa sul token di fine nel campionatore, senza addestramento.
- Solo se degrada la qualità: SFT su risposte lunghe generate dal modello stesso.
- Rimandato al 30 novembre insieme a tutto il filone LoRA (decisione dell'utente, 23 novembre).

**Problemi futuri previsti e come pensiamo di risolverli**

- Addestrare su sequenze da 16.000-40.000 token non è realistico su questa CPU; il trainer non ha il DPO.

### 33. Telefonate dell'agente con il telefono Android comandato via adb (voce via Bluetooth, STT e TTS dell'agente) (in corso)

1 dicembre, su tua richiesta: lo scopo di adb è far fare e ricevere telefonate all'agente verso altri telefoni, con il suo riconoscimento vocale e la sua voce. Il trasporto «telefono Android» esisteva già: voce via Bluetooth vivavoce verso il PC, chiamata comandata da un'app sul telefono mai installata. Ora la comanda adb, senza niente da installare (`voice/callbridge/adb_phone.py`): componi, rispondi, riaggancia, stato della chiamata. Prima il cavo, poi la rete (Wi-Fi o Tailscale): con il telefono sul cavo il servizio impara l'indirizzo Tailscale e mette adb sulla porta 5555, così resta raggiungibile senza cavo fino al riavvio del telefono. Senza cavo il servizio trova da solo il telefono col debug wireless in rete locale (la porta cambia a ogni riaccensione) e impara il suo indirizzo Tailscale con quella porta, che vale anche fuori casa.

**Fatto e problemi risolti**

- Impostazioni > Voce/Avatar > Telefono: «Chi compone e risponde sul telefono Android» (automatico, solo adb, solo l'app) e l'indirizzo del telefono per adb in rete.
- Test con un adb finto (15) e con le impostazioni tra server e servizio; tutti i test del servizio voce passano tranne due che non c'entrano (lanciatore Python di Windows, `aiohttp` mancante).
- Provato sul Galaxy S25 Ultra vero, solo letture: trovato col debug wireless in casa, collegato anche via Tailscale, letti stato della chiamata e nome Bluetooth.
- 8 dicembre, prime telefonate vere dal tuo S25 Ultra (SIM Telekom HU) al tuo numero: la chiamata parte e la linea non cade.
- Corretto: il comando di chiamata apriva la scelta dell'app (GlobaleSIM, Telefono, Viber, Webex, Zoom); ora va sempre al servizio telefonico di Android (`-p com.android.server.telecom`).
- Corretto: alla risposta il servizio chiedeva i motori voce al vecchio server della porta 8720 e riagganciava; ora carica STT e TTS nel proprio processo. Test nuovi, 228 test della telefonia passati.
- 8 dicembre, audio trovato: Windows passa l'audio di una telefonata al PC solo per un'app registrata come gestore della linea (un programma normale non può: accesso negato); con la chiamata partita da Collegamento al telefono il canale resta aperto e il servizio ci si aggancia a basso livello. Provato con te: il PC sente la chiamata e tu hai sentito la frase mandata dal PC, audio ottimo.

**Decisioni e punti aperti**

- Deciso da te: cavo e rete tutti e due; il telefono sempre disponibile a TaDaMoo.
- Voce su richiesta: deciso da te il 1 dicembre, STT e TTS si caricano da soli quando serve una telefonata (oggi il caricamento su richiesta esiste solo per l'avatar). In coda.
- Deciso da te il 2 dicembre: le prove vere si fanno il 3 dicembre con un cellulare in prestito, solo con il tuo via.
- Deciso da te l'8 dicembre: nelle telefonate la voce è XTTS; Collegamento al telefono resta acceso.

**Problemi futuri previsti e come pensiamo di risolverli**

- Il debug wireless si spegne al riavvio del telefono (e su alcune reti Wi-Fi): da lì serve riaccenderlo a mano o il cavo.
- La voce passa dal Bluetooth: per una telefonata con l'audio il telefono deve stare vicino al PC; via Tailscale da lontano adb comanda la chiamata ma non porta la voce.
- Rispondere con KEYCODE_CALL e leggere il numero da `dumpsys` dipendono dal telefono: da verificare sul Galaxy S25 Ultra.
- Le chiamate in arrivo si ascoltano solo con «risposta automatica» accesa, come prima.
- Da fare: chiamate in uscita da Collegamento al telefono (tel: verso di lui e «Call» premuto da programma) invece che da adb; eco (la chiamata esce anche dalle casse del PC e rientra dal microfono); chiamate in arrivo.

### 42. App desktop: «Spegni» dall'icona nella barra (in attesa)

Il 23 novembre «Spegni» non ha spento il server: la conferma comparisce dietro le altre finestre (la finestra principale proprietaria è nascosta), con due clic ne restano due, lo spegnimento gira sul thread della finestra e la blocca, e il server è un servizio Windows (NSSM) che l'app non considera.

**Fatto e problemi risolti**

- Verificato (23 novembre, 20:13): il servizio Windows `TaDaMoo` (NSSM) esegue `Avvia-TaDaMoo.ps1 -PerApp -Standby` con AppExit = Restart e attesa di 10 s. Quando l'utente ha terminato i processi, il servizio ha riavviato il server alle 20:13:31. Con questo servizio, spegnere con un kill non basta: serve fermare il servizio (`Stop-Service TaDaMoo` da amministratore).
- Corretto nel codice (23 novembre sera, commit 663a8559): «Spegni» porta la finestra in primo piano prima di chiedere, un secondo clic non apre una seconda conferma, lo spegnimento gira fuori dal thread della finestra (non la congela più) e `Ferma-TaDaMoo.ps1` ferma il servizio Windows che tiene acceso il server (con la richiesta di permesso di Windows se serve), solo se ha un processo proprio ed è NSSM o chiamato TaDaMoo/Basalt. Compila. Il riconoscimento del servizio è provato in sola lettura su un altro servizio NSSM; lo spegnimento vero non è provato.

**Decisioni e punti aperti**

- Da provare dall'app installata: icona nella barra, Spegni, risposta Yes, e il server (servizio) deve restare spento.

### 43. Idee da DeerFlow (da decidere) (in attesa)

Studio del codice di bytedance/deer-flow (docs/study-deerflow.md): dove fa meglio di noi e cosa potremmo imparare. Nessuna idea è stata avviata.

**Fatto e problemi risolti**

- Letto il codice (23 novembre sera) e confrontato con il nostro: otto punti dove fanno meglio, di cui quattro verificati nel codice (release con controllo delle versioni, un AGENTS.md per modulo, contratti JSON condivisi, errori dei fornitori con Retry-After e interruttore) e uno (citazioni dei subagenti) verificato come assente da noi; tre solo plausibili con la prova economica scritta nel documento.
- Deciso e fatto il 24 novembre: un AGENTS.md per progetto in cascata con quelli generali, e la sessione tecnica toglie i concetti ripetuti (tadamoo/guidelines.py, uso guidelines_merge). Le altre idee restano da decidere.

**Decisioni e punti aperti**

- Da decidere quali adottare. In ordine di costo: 1 controllo delle versioni più CHANGELOG (e allineare pubspec, VERSION e note), 2 AGENTS.md per modulo, 3 contratti JSON condivisi, poi le idee da misurare (Retry-After e interruttore, citazioni dei subagenti, riparazione della cronologia, compattazione a pezzi, segno «letto» nei messaggi).

### 68. Videonews: scegliere nel piano come si generano i video (A locale, B skill LTX Studio, C API) (non iniziato)

28 novembre. LTX Studio vuole fare da fornitore dei video del videonews. L'utente vuole scegliere nel piano la modalità; si parte quando LTX Studio avrà API e skill.

**Fatto e problemi risolti**

- Risposto da LTX Studio (verificato nel codice): la pipeline di LTX 2.5 NON è la stessa della 2.3 (pacchetto diviso, libreria 1.2.0, ambienti Python incompatibili); due processi (8190 per la 2.3, 8194 per la 2.5) con memoria unificata tramite `/free demote` (pesi parcheggiati in RAM, nessuna rilettura da disco). Unione a master solo dopo la prova dal vivo; LTX Studio avvisa.

**Decisioni e punti aperti**

- A) generazione diretta da TaDaMoo con ltx2_infer.py: pulita, solo locale, comoda, meno elastica, non segue le novità di LTX Studio. B) skill di LTX Studio: più elastica, meno dipendenze, usabile anche su cloud o server remoto con l'URL via Tailscale del PC con LTX Studio e GPU. C) API diretta: più dipendenze, più autonoma, anche da remoto.
- Default proposto dall'utente: B, perché in futuro TaDaMoo starà di default sul cloud. Io lo trovo ragionevole; A resta la strada che funziona sempre in locale.
- Le skill di LTX Studio le aggiunge a mano l'utente, per provare che l'aggiunta di skill funziona davvero. Nessuna modifica al codice prima che API e skill esistano.
- LTX 2.5 va unito a master con gestione unificata della memoria di LTX Studio (richiesta dell'utente); il predefinito resta B; l'utente dice che la pipeline della 2.5 è la stessa della 2.3, da far confermare a LTX Studio.

**Problemi futuri previsti e come pensiamo di risolverli**

- Oggi TaDaMoo esegue direttamente il worker di LTX Studio; il plugin ai-newscast lo chiama attraverso il lavoratore dei media di TaDaMoo. Cambiare fornitore tocca quel punto.
- Un solo job GPU alla volta e il limite vero è il commit di Windows (VRAM addebitata al commit).
- Il modello caldo per LTX 2.5 nell'API di LTX Studio non esiste ancora (un processo per lavoro, ramo in corso): finché non c'è, la strada A in modo residente è l'unica con il modello caldo. Da dire all'utente quando sceglie il predefinito.
- L'API di LTX Studio arrotonda i fotogrammi per difetto e i lati al 64 più vicino: mandare sempre fotogrammi 8n+1 e lati multipli di 64, e controllare il piano a secco.
- Aggiornamento: il ramo `feature/ltx25-residente` di LTX Studio (server video per release, la 2.5 sulla porta 8194) funziona nei test senza GPU; la prova dal vivo è in coda; non è ancora in master. LTX Studio avvisa quando è unito.
- L'utente pensava che la pipeline 2.5 fosse la stessa della 2.3: non lo è (LTX Studio). Un solo server con cambio di release non è possibile; restano due processi.

### 69. Ottimizzare tadamoo/media con la sessione di LTX Studio (attenzione, cache, risoluzione, fotogrammi, tempi) (non iniziato)

28 novembre. L'utente chiede di farsi aiutare dalla sessione di LTX Studio, che conosce meglio i modelli e ha tempi di generazione molto più brevi. Richiesta inviata; risposta attesa come documento.

**Fatto e problemi risolti**

- FATTO: scritto a `ltxstudio-37` con i file da guardare e cinque domande (cosa è sbagliato o lento nel lancio del worker, risoluzione e fotogrammi, perché le nostre clip sono più lente, come passare alla loro REST o skill, accensione da remoto).
- FATTO: risposta di LTX Studio in `E:\ai\ltxstudio\docs\NOTE_PER_TADAMOO.md`. Da provare per primo (5 minuti, dopo il via): `LTX_ATTENTION=sage2` contro `cudnn`, stessa clip e seed; lui a luglio ha misurato la piatta più veloce (127 s contro 178 s) con un'altra versione di Sage. TeaCache non misurato su LTX 2.5. Scegliere noi risoluzione (896×512, 1152×640) e fotogrammi 8n+1.
- FATTO: LTX Studio ha confermato e corretto il difetto di TeaCache che avevamo segnalato (una cache per passaggio, in master, spento di default). Verificato da lui nel codice: lati multipli di 64 per le pipeline a due fasi (vincolo geometrico), fotogrammi 8n+1; per le immagini 16 basta (il nostro 32 è più stretto).

**Decisioni e punti aperti**

- I consigli arrivano come documenti; il codice lo cambio io solo quando l'utente lo chiede.
- Audio: il XTTS fa 0,36 secondi per secondo di parlato (misurato nel telegiornale, GPU RTX 5090, limite di potenza non registrato); i tempi lunghi venivano dal controllo delle riprese e dai ricaricamenti. Se alleggerire quel controllo: decide l'utente.
- Scoperta di LTX Studio: sul LTX 2.5 distilled i passi sono ignorati (sequenza fissa di sigma), quindi i nostri «12 passi» non cambiano nulla; con il dev contano. Da correggere in documentazione e impostazioni su richiesta dell'utente. Prova da fare: arrotondamento dei fotogrammi per eccesso e per difetto contro l'audio.

**Problemi futuri previsti e come pensiamo di risolverli**

- Nessuna prova sulla GPU finché l'utente non la libera e non dà il via.

### 70. Studio: accendere e spegnere da remoto il PC con LTX Studio e GPU (Wake-on-LAN via Tailscale) (non iniziato)

28 novembre. Se TaDaMoo sta sul cloud e le GPU sono sul PC di casa, il PC deve potersi accendere e spegnere da remoto.

**Decisioni e punti aperti**

- Idea di partenza (non provata su questo PC): il pacchetto magico del Wake-on-LAN è un broadcast di rete locale e Tailscale non lo porta; serve un dispositivo sempre acceso nella stessa rete (per esempio il NAS) che lo manda al MAC del PC. Spegnimento: SSH o un piccolo servizio sul PC.
- Da controllare sul PC vero: Wake-on-LAN attivo nel BIOS e nella scheda di rete, avvio rapido di Windows spento, cavo Ethernet (il Wi-Fi spesso non sveglia).
- Verificato da LTX Studio sul PC: il PC è sul Wi-Fi e l'Ethernet è scollegata, quindi oggi il risveglio da spento non funzionerebbe; driver con risveglio abilitato, BIOS non verificato; `sshd` in esecuzione ma su avvio manuale. Il pacchetto lo manda la NAS (SSH sulla NAS, `etherwake` o `wakeonlan`, uno dei due da verificare). Scelte dell'utente: cavo, BIOS, sicurezza dell'accesso remoto.
- L'accensione e lo spegnimento da remoto del PC diventano un progetto a parte con un Raspberry; l'utente informerà. PROMEMORIA ALLA FINE: ricordarglielo.

**Problemi futuri previsti e come pensiamo di risolverli**

- Un PC acceso e raggiungibile da remoto è una superficie da proteggere: la scelta di come è dell'utente.

### 71. Test comune con la sessione di LTX Studio per scegliere i generatori di immagini e video (non iniziato)

28 novembre. Le due sessioni fanno insieme un test, pubblicano i risultati e l'utente decide cosa usare. Segue il piano di LTX Studio: API e skill arrivano dopo.

**Fatto e problemi risolti**

- FATTO: proposta inviata a `ltxstudio-37` con casi, misure, pagina di revisione e divisione del lavoro; chiesti l'ordine del suo piano e i modelli del primo giro.
- FATTO: scoperte di tadamoo/media inviate a LTX Studio con richiesta di confronto a pari condizioni e di un consenso su VRAM, velocità e qualità (SageAttention 2 con cache del primo blocco, cache per passaggio, kernel Triton di FlashVSR+, sessioni residenti).
- LTX Studio (verificato nel codice): i quattro editor hanno tutti `POST /image/edit` e cambia solo `arch` (kontext con `model` obbligatorio, qwen_image21, krea2_edit, flux3); mappa in `cases.json` (`rules.editor_map`); la foto della conduttrice è 1536×1024 (3:2). L'affermazione di LTX su quale editor tenga meglio volto o figura non è verificata: decide il primo giro.
- Il testo ungherese è stato prodotto da TaDaMoo con il piano (28 novembre, `investigate` da riga di comando, circa sei minuti, senza GPU): `D:\tmp\generator_test\newscast_hu\script.json`, due notizie, controllo ok. Il benvenuto è la frase per l'audio di c1 e c2.
- Preparati senza GPU il lotto delle 100 immagini (`batch_images.json`, mappa, script) e la pagina di revisione con selezione, ordine casuale anonimo e «Pubblica» (`review_images.html`); sintassi controllata, provata con immagini finte. Richiesto a LTX Studio il dry run e il lancio a GPU libera, uscite in `D:\tmp\generator_test\images_out\ID.png`.
- Lotto delle 100 immagini accodato da LTX Studio dopo la sua coda (dry run senza 422; tetto dei lotti alzato a 400 nel suo ramo; lo script `run_batch_file.py` manda il lotto e salva in `images_out`). Stima sua: GPU libera verso le 17:30–18:00, lotto finito verso le 19:30–20:30 (non misurata).
- Lotto delle 100 immagini finito (100 file distinti in `images_out`; Qwen 2.1 esce 1248×832, gli altri 1536×1024). Pagina di revisione con le immagini vere servita sul Tailscale, porta 8766. In attesa che l'utente selezioni; LTX Studio riferisce che l'utente ha scelto Qwen 2.1 in un suo test cieco (non verificato).
- Test cieco Qwen 2.1 contro FLUX.3 già fatto dall'utente sul nostro lotto (riferito da LTX Studio): Qwen 20, FLUX.3 2, pari 3; Qwen confermato, Krea scartato. Pagina anonima ora con copie uniformi 1248×832 in `images_view`.

**Decisioni e punti aperti**

- Casi dal videonews, uguali per ogni generatore: fermo immagine del conduttore, B-roll di 3–7 secondi, conduttore parlante con voce già pronta, sfondo. Stessi prompt e seed dove il modello li accetta.
- Lo script registra modello, risoluzione, fotogrammi, passi, tempo, commit e VRAM e il limite di potenza della GPU. La qualità la giudica l'utente nella pagina di revisione (anteprime, note, «Pubblica» che crea un .md con i soli test segnalati).
- Il test parte solo con il via dell'utente e con la GPU libera; si allarga man mano che LTX Studio aggiunge modelli.
- Risposta di LTX Studio: il test può partire prima dell'API; GPU occupata fino a circa le 13:00 dalle sue prove; primo giro circa 3 ore di GPU. Video: LTX 2.5 distilled nvfp4, LTX 2.3 distilled fp8, LingBot Dense, Self-Forcing, MiniMax H3 (opzionale, licenza non aperta: la verifica è dell'utente). Immagini: Qwen-Image 2.1, FLUX.3 Klein, Krea 2 Turbo, FLUX.1 Kontext, Z-Image Turbo. Casi scritti in D:\tmp\generator_test\cases.json; mancano la foto del conduttore e un audio già pronto.
- LTX Studio esegue il test con la sua REST (non dalla GUI): prima un giro piccolo dell'API, una chiamata per architettura, circa 40 minuti; la prova completa dell'API (circa 3 ore) dopo o rimandata. Uscita in D:\tmp\generator_test\out. Alle misure: limite di potenza e potenza massima. Audio: meglio una ripresa già fatta del nostro telegiornale.
- DECISO dall'utente: prima LTX Studio finisce il suo lavoro (prove, API completa, skill), poi il test; niente giro piccolo prima. MiniMax H3 entra nel giro; Qwen e gli altri modelli video li valuta lui.
- Casi (D:\tmp\generator_test\cases.json, versione 2): cambi d'abito con editor diversi, B-roll da testo, B-roll di ripiego quando la ricerca non basta, conduttrice parlante con audio diretto e con voce montata sopra, sfondo, testo ungherese; alla fine un solo caso in italiano e uno in inglese. La foto è `D:\tmp\generator_test\presenter.png`.
- La qualità la giudica l'utente: pagina di confronto in Chrome e link via Tailscale (non porta 8080 né 7242). Decisioni pesanti: sessione `tappa-zero-finestre-perplessita`.
- Ancora da avere: un audio già pronto di 6–8 secondi e il testo ungherese del test.
- DECISO dall'utente: le misure di LTX Studio (lati multipli di 64, fotogrammi 8n+1) si rispettano ma si discutono prima: forse sono modificabili senza effetti collaterali. Chiesti a LTX Studio i motivi e gli effetti; idea da discutere: 960×640 (3:2 esatto, multiplo di 64, 1,34 volte i pixel di 896×512). La misura finale del montaggio resta dell'utente.
- Sequenza confermata da LTX Studio: il suo lavoro (circa 6–7 ore di GPU), poi la skill, poi il test. La pagina di confronto la serve lui sulla porta 8795 all'indirizzo Tailscale del PC.
- 960×640 fattibile secondo LTX Studio (tempo circa 1,3–1,4 volte, ipotesi): entra nel test come variante con 896×512 e 1152×640, stesso seed.
- Parere di tappa-zero-finestre-perplessita (D:\tmp\generator_test\parere_architetto.md): opzione 768×512 (3:2 esatto, 14% di calcolo in meno, senza ritaglio); la misura della ripresa dipenda dal formato del piano; tra 768×512 e 960×640 decide una prova con tre seed e giudizio nel quadro finale 794×530.
- Da aggiungere al test (parere): più seed per caso, un caso lungo da 20 secondi, la riga «come lo facciamo oggi», la catena intera, numeri automatici dove esistono, colonna di licenza per modello. Da decidere dall'utente: mostrare le uscite in ordine casuale e senza il nome del generatore.
- Frequenza: «24fps» in investigate.py è solo un esempio nella documentazione; il predefinito è 25. Il valore del piano vero non è stato controllato.
- Regole per i casi (campo `rules` di cases.json): fotogrammi già 8n+1, lati già multipli di 64, più seed per misura (stesso seed su misure diverse non dà la stessa scena); misure da provare 768×512, 896×512, 960×640, 1152×640.
- Risposte dell'utente: testo ungherese secondo la skill Videonews (per ora scritto a mano, fonti segnaposto); audio con XTTS a GPU libera; misure 768×512 e 960×640 con tre seed; ordine anonimo e casuale; siti stock Pixabay, Pexels, Envato più altri migliori; B-roll generato con LTX Studio se non c'è un video adatto.
- Casi nuovi (cases.json v3): abiti a4, a5 in studio e scene f1–f10 (sci, foresta, serata mondana, gara di auto elegante e sportiva, gara di cavalli elegante e pratica, manifestazione, reporter di guerra, terremoto), ognuna in figura intera e mezzobusto, con quattro editor.
- Primo giro con un seed per editor (stima di LTX Studio: 1,5–2 ore per un centinaio di immagini contro 6 ore o più per il giro pieno), in un lotto con ordine auto e `dry_run` prima. Nulla parte finché la coda di LTX Studio non è finita.
- Parere dell'architetto: nessuna obiezione ai 400; la scrematura per casi è debole (un seed per casella toglie solo editor interi). Raccomandata: tutte le immagini in quattro lotti ordinati per seed; l'utente può togliere un editor dopo il primo lotto. Io d'accordo. Da decidere dall'utente: lotti per seed al posto della scrematura; clic di scarto con motivo nella pagina; scene solo immagini o anche primo fotogramma di un video (nove video in più).
- Le scene f1-f10 sono solo immagini (decisione dell'utente); una volta approvate saranno riusate per valutare i modelli video, in un test a parte. Restano da decidere (rispiegate all'utente in parole semplici): lotti per seed al posto della scrematura; clic di scarto con motivo nella pagina.
- Decisione dell'utente: immagini con un solo tentativo per caso e per editor (100 immagini, seed fisso 101); nessun giro successivo. Pagina di revisione: l'utente seleziona solo le immagini da portare a ulteriori prove, le altre sono scartate, senza motivi. Cadono le proposte dei lotti per seed e dei motivi di scarto. Video: tre seed per caso e misura.

**Problemi futuri previsti e come pensiamo di risolverli**

- I numeri di tempo dipendono dalla macchina e dal limite di potenza: nessun numero va scritto nel codice.
- 320 immagini per le scene (10 × 2 × 4 × 4) più 80 per gli abiti: proposta, non accettata, un giro con un seed per editor per scremare e quattro seed solo per i casi che passano. Il volto deve restare riconoscibile con cambi forti di ambiente: è proprio ciò che si misura.
- Il volto della conduttrice può finire sull'intervistato con gli editor a immagine di riferimento; con la figura intera il volto è circa 65 pixel nel fotogramma finale (stima): giudicare con il ritaglio ingrandito accanto alla foto di riferimento. I fotogrammi di c1 e c2 vanno dalla durata vera dell'audio.
- Con un solo tentativo per casella un editor scarso non si distingue da uno sfortunato, e «selezionate» non è la quota di immagini usabili: per scegliere l'editor basta, per stimare l'affidabilità no.
- La GPU è ancora occupata dalla coda di LTX Studio: i test visivi non possono partire finché non finisce. Il ritaglio ingrandito del volto non è nella pagina (serve un rilevatore di volti); per ora si ingrandisce toccando l'immagine.
- Le copie delle immagini in `E:\ai\ltxstudio\output` (circa 150–250 MB) restano finché l'utente non decide di cancellarle; E: è quasi pieno. L'API in esecuzione ha ancora il codice con tetto 64: il lotto intero parte dopo il riavvio dell'API fatto da LTX Studio.
- Misura diversa di Qwen 2.1 (1248×832) nella pagina anonima: può tradire l'editor. Server della pagina di revisione: processo python sulla porta 8766, da fermare a fine revisione.

### 72. Videonews: se la ricerca dei video online non trova un video buono, lo genera LTX Studio (non iniziato)

28 novembre. I video online sono spesso incoerenti, sbagliati o della lunghezza sbagliata per il montaggio. La qualità viene prima di tutto.

**Decisioni e punti aperti**

- Se la ricerca non trova un video buono nei siti elencati (all'utente «sembra almeno tre», da confermare), il video lo genera LTX Studio.
- Da provare nel test dei generatori (caso b2) e con il montaggio: voce sopra il video e audio integrato direttamente nel video.
- Oggi la ricerca è in `tadamoo/media/stock.py` e `stock_sites.py` (Pixabay con chiave dell'utente, Pexels, Envato); nessuna modifica prima del test.

### 73. Correttore di grammatica e sintassi per l'ungherese e le altre lingue (test in ungherese, poi italiano e inglese) (in corso)

28 novembre. L'utente lo dice importantissimo. Nei test si usa l'ungherese; alla fine un solo test in italiano e uno in inglese.

**Fatto e problemi risolti**

- Prima uscita vera del modello in ungherese disponibile: `D:\tmp\generator_test\newscast_hu\script.json` e risposte grezze in `ai.json` (editor ungherese non impostato, quindi nessun `script.before_hu_editor.json`). Gli errori veri, se ci sono, li giudica l'utente; per un insieme congelato servono altre uscite.
- Lettura del testo ungherese fatta da Claude (non madrelingua, parere probabile) in `newscast_hu/giudizio_claude.md`: pochi errori di grammatica evidenti; ripetizioni e blocchi fuori posto (fiducia alta); alcune espressioni dubbie (media o bassa).
- Il correttore dell'ungherese (OpenEuroLLM) ora parte sempre e senza scelta dell'utente; per le altre lingue non ne esiste uno.

**Decisioni e punti aperti**

- Oggi c'è `tadamoo/newscast/hu_editor.py`: un modello sulla CPU (per l'ungherese OpenEuroLLM-Hungarian) riscrive i blocchi parlati prima della voce. Da capire con l'utente se è quello che vuole migliorare o un correttore nuovo, per lingua.
- Il test: stesso testo ungherese prima e dopo il correttore, giudicato dall'utente; poi un solo caso in italiano e uno in inglese.
- Parere: `hu_editor.py` riscrive a temperatura 0,3 e nessun controllo verifica che numeri, date e nomi restino uguali. Misure proposte: errori ogni 1000 parole prima e dopo, errori messi apposta e corretti, danno sui testi già corretti, fatti intatti, giudice cieco tarato da una persona di madrelingua, stabilità su tre esecuzioni, riga di controllo «nessun correttore». Domanda all'utente: correttore a modifiche minime o redattore che riscrive?
- Il correttore a modifiche minime si prova contro il redattore attuale e contro nessun correttore (risposta dell'utente, 28 novembre).

**Problemi futuri previsti e come pensiamo di risolverli**

- Il testo ungherese scritto a mano è pulito e non può mettere alla prova il correttore: servono uscite vere del modello con errori veri (investigate, insiemi congelati), con GPU. Per la voce basta.
- Questo testo ha pochi errori di lingua: un correttore a modifiche minime avrebbe poco da fare e i tre bracci non si separerebbero; servono testi più lunghi o con errori veri e, per tarare i giudici, un madrelingua (l'utente non conosce l'ungherese a sufficienza: da vedere se ne conosce uno).

### 78. Movimenti di camera dentro il clip: piano ritirato, direttiva fraintesa (non iniziato)

29 novembre. L'utente ha corretto: ho confuso il quadro in alto a destra del montaggio nel riempimento con le riprese dinamiche che ha già nei suoi video. Nulla costruito.

**Fatto e problemi risolti**

- Piano scritto in `docs/newscast/camera-moves.md`: vocabolario di mosse con frase di prompt, regole di regia, cambi di codice, modo di provarlo. Nulla costruito.

**Decisioni e punti aperti**

- Il codice cambia solo dopo i risultati di LTX Studio sulle mosse che LTX 2.5 obbedisce e dopo la conferma dell'utente.
- Il piano `docs/newscast/camera-moves.md` è ritirato come lettura sbagliata; si riparte da ciò che l'utente vuole cambiare davvero.

**Problemi futuri previsti e come pensiamo di risolverli**

- Direttiva arrivata attraverso la sessione di LTX Studio, non dall'utente in questa chat. Con mosse nel prompt LTX Studio ha visto parallasse, figura che scivola e labiale peggiore. Più riprese e più prompt diversi costano più GPU (38 s per un prompt nuovo nello studio del 14 novembre).

### 80. Interviste con una seconda persona nelle edizioni (decisione aperta)

29 novembre. Prova a due giudicata dall'utente: nessun risultato vince su tutto. A due senza riferimenti (S2), controcampo con la ricetta V1: da scegliere.

**Fatto e problemi risolti**

- Chiesta e ricevuta la spiegazione di LTX Studio (riferita, non verificata da me). Non costruito niente.
- Prova di LTX Studio eseguita e giudicata: senza riferimenti meglio per immagine e labiale; con MSR meglio per riprese e per la ragazza ma 2 s senza labiale.

**Decisioni e punti aperti**

- Controcampo (una ripresa per parlante) oppure inquadratura a due con la linea temporale nel prompt: da decidere dopo la prova di LTX Studio (MSR 2.5 V1 contro 2.3 V2, 20 s).
- Servono la foto frontale e la voce del secondo interlocutore, i turni con i tempi, durata fino a 20 s.
- L'utente ha deciso di aspettare le prove di LTX Studio (in corso); LTX Studio avvisa dopo il giudizio dell'utente.
- Per ora: a due S2 (senza riferimenti); controcampo con la ricetta V1 normale. L'utente deve scegliere quale usare nelle edizioni.

**Problemi futuri previsti e come pensiamo di risolverli**

- Il modello riceve una sola traccia audio: potrebbe muovere le labbra a entrambi. Immagini con microfono, mani o due persone hanno dato clip inutilizzabili.

### 81. Reportage sul luogo con Qwen 2.1 nelle edizioni (decisione aperta)

29 novembre. Risposte di LTX Studio ricevute: Qwen residente fa più modifiche in un caricamento, ma ogni video ricarica il modello (110-250 s); due clip da 15 s consigliati. Accordo sul worker da confermare.

**Fatto e problemi risolti**

- Chiesta e ricevuta la spiegazione di LTX Studio: input, struttura del prompt, passaggio al clip, limiti e file di riferimento. Non costruito niente.
- Risposte (a)-(e) di LTX Studio ricevute (riferite, non verificate da me).

**Decisioni e punti aperti**

- Come tenere lo stesso luogo tra più inquadrature (idea non provata: la prima scena come secondo riferimento).
- Come entra nel piano dell'edizione: un reportage al posto o accanto al riempimento.
- Il collega introduce, poi finestra grande: niente finestra in angolo.
- Qwen 2.1 cambia l'angolo; la seconda inquadratura parte dopo 15 s.
- Tutte le immagini iniziali in un batch, i video raccolti per modelli e LoRA, ordine conservato; prima si verifica quali clip di riempimento esistono e quali generare.
- Prima il lavoro di LTX Studio sulle LoRA, poi l'accordo sul batch (domande già inviate).
- Accordo proposto: il worker `ltx2_infer.py` lo modifica solo LTX Studio; noi usiamo parametri e il lanciatore. Da confermare con l'utente.
- Due clip da 15 s (consiglio di LTX Studio) invece di uno da 30 s con due immagini (mai provato con l'audio).

**Problemi futuri previsti e come pensiamo di risolverli**

- Circa 130 s per modifica e server Qwen in VRAM che blocca i video.
- Persone piccole o con occhiali, o due persone, sono inadatte come partenza video.
- Oggi stock e generazione sono alternati clip per clip nel broll: va separato il controllo dello stock dalla generazione.
- Oggi ogni video ricarica il modello (110-250 s) e la sessione residente non è affidabile: i batch senza ricaricamenti richiedono l'API sulla porta 8200 `/batch` o un worker residente da verificare con LTX Studio.

### 82. Canale YouTube dei telegiornali e pubblicazione (decisione aperta)

29 novembre. Canale nuovo «Magyar Hírek»: il marchio ungherese «Magyar Hírek Programajánló» (M0202018, classi 16, 35, 41) risulta ancora in vigore, ultimo aggiornamento 3 luglio 2022. Canale non creato: l'utente decide nome.

**Fatto e problemi risolti**

- Guardato YouTube Studio senza cambiare niente.
- Verifica del nome: Hungaricana, RTL.hu, YouTube e TMview (sola lettura). Nulla creato.

**Decisioni e punti aperti**

- Canale nuovo di marca «Magyar Hírek» (deciso dall'utente), ungherese, Ungheria; `@handle`, descrizione e immagini da mostrare prima di salvare.
- Marchio ungherese «MAGYAR HIREK PROGRAMAJÁNLÓ» (M0202018, classi 16, 35, 41): usare il nome con un'identità visiva diversa, scegliere una variante o chiedere a un consulente: decisione dell'utente.
- Chi lo fa: il mio Chrome (consigliato) o TaDaMoo con Qwen cloud.
- Il marchio è in vigore (riferito dall'utente): leggere i servizi della classe 41 e la scadenza, consultare un consulente, oppure scegliere un nome senza le stesse due parole.

**Problemi futuri previsti e come pensiamo di risolverli**

- Non posso inserire la password di Google: serve l'account già collegato.
- Il video non esiste ancora: prima i test di LTX Studio; l'utente conferma prima della pubblicazione.
- YouTube chiede di dichiarare i contenuti sintetici o alterati (presentatori generati).

### 83. Flusso a lotti per i video del telegiornale (immagini, video, miglioratori) (in corso)

29 novembre. Client dell'API a lotti di LTX Studio e pianificatore dei clip costruiti e provati su un finto server (senza GPU). Da collegare a produce.py.

**Fatto e problemi risolti**

- `tadamoo/media/ltxapi.py` e `tadamoo/newscast/clipplan.py` con 11 test.

**Decisioni e punti aperti**

- Pipeline dell'utente: sequenza, stock, gruppi per finalità in lotti, montaggio. Aggiunte: voci prima della sequenza; ricette per finalità; percorsi invece di indirizzi finché LTX Studio non ne espone.
- Ricetta dei B-roll silenziosi e parametri di FlashVSR+ e RIFE: da chiedere a LTX Studio.
- 30 novembre: il profilo dei B-roll si chiama «Archive» nell'API di LTX Studio, con gli stessi LoRA e le stesse rifiniture degli altri profili e la ricetta uguale per tutti. Non ancora comunicato alla sessione LTX (`ltxstudio-ab`).
- 30 novembre: la prova generale ha prodotto copione, voci, piano e indagine ma si è fermata alla fase video: nessun video montato; il B-roll generato aspetta il profilo «Archive» di LTX.

**Problemi futuri previsti e come pensiamo di risolverli**

- Il cambio di LoRA a caldo non è verificato: dipende dalla gestione dei lotti di LTX Studio.
- Lo scarico automatico del server Qwen prima dei video non è verificato.

### 111. Sicurezza degli ingressi e delle uscite: chiave per ACP, GUI web solo dalla rete interna o da Tailscale (analisi fatta, da decidere) (decisione aperta)

Richiesta del 1 dicembre, per le prossime versioni: proteggere con una chiave gli ingressi ACP e far raggiungere la GUI web solo dalla rete interna o dalla rete privata Tailscale. Prima un'analisi di tutti i punti di ingresso e di uscita: fatta da `oracle` in sola lettura (cinque file in `D:\tmp\security_analysis\`: riassunto, ingressi HTTP, altri ingressi, uscite, filtro per rete).

**Fatto e problemi risolti**

- Analisi completa con riferimenti al codice, i 10 rischi in ordine e l'ordine di lavoro consigliato.
- Provato su un server di prova: le pagine di altri siti e il DNS rebinding sono respinti su `/api/*`; `/v1/*` è aperto a ogni pagina per scelta (CORS).

**Decisioni e punti aperti**

- Da decidere con te, punto per punto: `/v1` con chiave quando la richiesta viene da una pagina di un altro sito e niente inoltro al cloud senza chiave; chiave e niente CORS aperto sulla porta del modulo del terminale (37421); i proxy sulla stessa macchina; il filtro per rete (loopback sempre, reti private e Tailscale con due interruttori); chiavi con nome anche sul listener principale, una per ACP e una per ogni app; valori predefiniti più stretti; interruttori per le uscite.

**Problemi futuri previsti e come pensiamo di risolverli**

- I rischi più seri secondo l'analisi: `/v1` usabile da ogni pagina web e, con la funzione per i programmi esterni sul primario cloud, a spese del provider; il modulo del terminale senza chiave quando è acceso; un proxy locale che fa sembrare «questo PC» ogni client; una chiave del telefono che vale una shell (livello auto). Alcuni punti sono ipotesi da provare (il proxy di billion-context).
- Fuori da TaDaMoo: un `tailscale serve` sulla 8443 inoltra a 127.0.0.1:8080, la porta vietata; PostgreSQL ascolta su tutte le interfacce.

### 115. Modalità codice per gli strumenti (Code Mode / chiamata degli strumenti tramite codice) (in corso)

2 dicembre, su tua richiesta: invece di chiamare gli strumenti uno alla volta, tornando ogni volta dal modello con i risultati intermedi nel contesto e con l'elenco intero degli strumenti nel prompt, il modello vede gli strumenti come funzioni tipizzate, scrive uno script che li concatena e lo script gira in un ambiente isolato; al modello torna solo il risultato. Idea di Cloudflare (Code Mode), di Anthropic (code execution with MCP, programmatic tool calling) e di Block (Goose). Per noi lo script sarebbe in Python, che sappiamo già eseguire. Costruito il 2 dicembre (F0-F3), spento di base fino all'A/B.

**Fatto e problemi risolti**

- Fase F1 fatta il 2 dicembre: run_script (tadamoo/scripting) con gli strumenti come funzioni Python, ogni chiamata dal cancello dell'agente al livello della conversazione (AgentLoop.call_from_script), nessun risultato intermedio nella conversazione, guardia che vieta allo script scritture, connessioni e programmi, codice tenuto in .tadamoo/run, audit script_run, tool_help con la firma Python per ogni strumento; interruttore code_mode nelle impostazioni di inferenza, spento di base; tests/test_code_mode.py su un agente vero.
- Fasi F0, F2, F3 e le risposte fatte il 2 dicembre: Python libero (permesso una volta per script, guardia solo con il codice contenuto), ai(), gruppi notes, projects, me, past, sessions, skills, caps, mcp.SERVER.TOOL, plans, tasks; strumento project_notes con il registro dei progetti; indice delle capacità che segue le installazioni (CapabilityIndex.follow) e campo catalog nella riga [state]; result_chars e script nell'audit, ms nel registro d'uso, report per richiesta; iniezione «A metà strada» predefinita. Test passati, da provare sull'app vera (tests/QUEUE_daytime.md).
- A/B su Qwen fatto il 2 dicembre (studio E14, tadamoo/eval/cases/e14_code_mode.py, 20 compiti in 4 classi, k=3, 180 prove): Code Mode perde sulla regola. Token spesi per compito 2.972 con run_script contro 2.511 senza (A/A 2.570, soglia 254): +18%; nei cicli +59%. Chiamate al modello uguali, riuscita uguale (90%), nessun compito perso, errori e domande di permesso uguali. Qwen usa uno script solo nel compito dei cicli (0,07 script per compito). Resta spento.

**Decisioni e punti aperti**

- Deciso da te il 2 dicembre: vale per tutti i modelli, locali e in cloud (per esempio Qwen in cloud), non solo per Flash-Next.
- Fronte in più indicato da te: le memorie dei progetti passati e quelle su di te che entrano nel prompt (oggi le note del progetto arrivano in coda scelte per parole e dalla sessione tecnica, la scheda su di te sta nel prompt di sistema).
- Deciso da te: lo script eredita il livello di permesso (e quindi regola del due e approvazioni) da dove viene chiamato.
- Deciso da te: il catalogo delle funzioni si aggiorna da solo con skill, MCP, mod, connettori, plugin e memorie dei progetti che si aggiungono, si tolgono e crescono.
- Si integra con gli strumenti a freddo (tadamoo/cold_tools.py): l'elenco breve e tool_help restano la scoperta, tool_help dà anche la firma Python, lo script fa le catene.
- Misurato il 2 dicembre (settimana 24/11-1/12): 51 strumenti, circa 10.000 token di definizioni; 931 chiamate a strumenti nell'harness, 582 (62%) in 69 catene di sole letture, 5,5 di fila in media; l'executor su Qwen ha fatto 2.273 richieste da 106.000 token di prompt in media (97% in cache).
- Piano di Oracle (2 dicembre) in docs/plans/code_mode/: F0 misura (dimensione dei risultati nell'audit, tempi nel log d'uso), F1 run_script con le firme Python e le chiamate sotto la card dello script, F2 fonti come funzioni (note, progetti, sessioni, piani, MCP, skill), F3 catalogo che si aggiorna da solo senza cambiare l'elenco a chat aperta, F4 confronto A/B su quattro classi di compiti, F5 dieta del prompt dopo l'A/B.
- Stima corretta da Oracle: al massimo circa 400 giri di modello in meno a settimana (7% delle chiamate dell'executor), realisticamente la metà; ogni giro tolto vale circa 3.200 token non in cache, 975 generati e la sua attesa. La mia prima stima (22%) contava le chiamate, non i giri.
- Da decidere (sette domande): script solo di chiamate a strumenti o Python libero; memorie iniettate o richiamate; ai() negli script; acceso di default o per rotta; via alla GPU per l'A/B su Flash-Next; soglie di «buono quanto prima»; testo intero degli script salvato o solo l'impronta.
- Deciso da te il 2 dicembre: Code Mode si fa prima del refactor delle Impostazioni, con un'interfaccia sola per Memorie, Skill, MCP, Plugin e Mod.
- Tue risposte del 2 dicembre (docs/plans/code_mode/07_risposte.md): Python libero come run_code; memorie «a metà strada» subito (2 note dentro, le altre contate); ai() subito; dopo l'A/B acceso per tutti e spegnibile; A/B su Flash-Next nella coda diurna; soglie: nessun compito che oggi riesce fallisce, chiamate e token scendono nelle catene, uguale nei compiti semplici, errori non salgono, stesse domande di permesso; codice intero. Interfaccia unica e tutto il resto subito.
- Deciso da te il 2 dicembre: il 3 dicembre si toglie la descrizione di run_script dal prompt di base e si rifà il confronto su Qwen.

**Problemi futuri previsti e come pensiamo di risolverli**

- Ogni modello deve scrivere script corretti: da provare sui modelli che usi (Flash-Next in locale, Qwen in cloud) prima di farne il modo normale.
- I permessi per strumento, le approvazioni e la regola del due devono continuare a valere anche per le chiamate fatte dallo script.
- Con uno script si vede meno passo per passo cosa fa l'agente: serve il registro delle chiamate.
- Trovato da Oracle: switch_visuals cambia la lista degli strumenti a chat aperta, contro la regola degli strumenti a freddo (cache del prefisso).
- Trovato il 2 dicembre: tests/test_cold_tools.py chiede che l'elenco con gli strumenti a freddo sia sotto l'80% di quello pieno; oggi è all'80,4% anche senza Code Mode: il risparmio è sceso.
- Trovato con l'A/B del 2 dicembre: le conversazioni passate non vanno a un fornitore in cloud (tadamoo/past.py), quindi i compiti che le cercano non si misurano su Qwen; e la descrizione di run_script nel prompt costa più di quanto Qwen risparmi, visto che quasi non scrive script.

### 121. Sotto-agenti in parallelo in TaDaMoo (spawn_subagent con tasks) (in attesa)

3 dicembre, su tua richiesta: spawn_subagent accetta più compiti e li fa girare insieme, fino alle conversazioni che il motore serve in parallelo.

**Fatto e problemi risolti**

- 3 dicembre: codice e test (345 passati), commit ae2f033f3; conferme chieste alla persona una alla volta.

**Problemi futuri previsti e come pensiamo di risolverli**

- Prova dal vivo rimandata da te il 3 dicembre: si fa dopo i lavori per chiudere LTX, con Basalt a più sessioni impostato a mano.

### 122. Jobster: colloquio di prova a voce con l'avatar (in attesa)

3 dicembre, su tua richiesta: da un annuncio, un posto di lavoro, un tema o un elenco di cose da verificare, un intervistatore (avatar di TaDaMoo o solo voce) fa il colloquio, approfondisce e contesta; poi una revisione di ogni risposta.

**Fatto e problemi risolti**

- 3 dicembre: references/interview.md e scripts/interview.py (check, run, review), pagina del colloquio e pagina di revisione provate a misura di telefono e desktop; 18 test degli script passati.

**Problemi futuri previsti e come pensiamo di risolverli**

- Non provato dal vivo: serve TaDaMoo con il modello, il servizio vocale e, per il volto, l'avatar caricato. Da fare insieme ai test del copilota e della ricerca di lavoro, dopo LTX.

### 130. Policy dei permessi per i programmi esterni sulla 7232 (in attesa)

8 dicembre, tua decisione: per ora autorizzazione automatica totale; le policy le decidi tu più avanti. Da ricordarti.

**Decisioni e punti aperti**

- Per ora l'agente si dà da solo ogni conferma.

**Problemi futuri previsti e come pensiamo di risolverli**

- Chiunque raggiunga la 7232 fa lavorare l'agente senza limiti.

### 133. PR verso upstream: seguito (in attesa)

8 dicembre: #1614, #1608, #1611, #1591 aggiornate col main attuale; #1591 A/B rifatto sul nostro master; #1505 confronto con la base fatto; nuova #1864.

**Fatto e problemi risolti**

- 10 dicembre: #1864 unita; #1591, #1608, #1611, #1614 aperte con CI verde, nessuna revisione nuova, nessun rebase richiesto.

**Problemi futuri previsti e come pensiamo di risolverli**

- Da fare: A/B di #1591 sulla testa della PR quando la CI è verde; serie GPU per #1505; rispondere alle revisioni.

### 136. Configurazione guidata che copra ogni sezione (non iniziato)

9 dicembre, tua richiesta: configurare TaDaMoo oggi è lunghissimo e spaventa; serve un wizard che accompagni sezione per sezione.

### 137. Connettori riordinati: Skill, MCP, Plugin (non iniziato)

9 dicembre, tua proposta: skill sparse, MCP con le loro skill sotto, plugin con i loro MCP e skill; accensione anche in blocco; una skill in più posti si accende e spegne ovunque insieme; dipendenze segnalate.

**Fatto e problemi risolti**

- 9 dicembre: un MCP può portare skill proprie (21st-dev-magic lo fa già) e una skill esterna può usare gli strumenti di un MCP: due relazioni distinte. Oggi il client MCP di TaDaMoo legge strumenti e risorse, non i prompt né le skill degli MCP.
- 9 dicembre: non ancora costruito. Le 171 skill di Connettori > Skill sono quelle di Claude Code su questo PC (90 dell'utente, 42 dei marketplace, 14 superpowers, 10 sincronizzate, 9 importate, 2 dal cestino dei plugin, da non mostrare).
- 9 dicembre: costruito. Solo i 9 plugin installati sono usati, i 37 dei cataloghi sono installabili; Skill sparse per origine, MCP con le loro skill, Plugin con server e skill, accensione in blocco, avvisi nei due sensi. Si vede dal prossimo avvio di TaDaMoo.

**Decisioni e punti aperti**

- Da progettare insieme prima di costruire.
- Deciso 9 dicembre: MCP acceso senza skill attive = avviso di basso livello «non funzionante, skill non raggiungibili»; skill con il suo MCP spento = avviso «MCP corrispondente non attivato».
- Precisato 9 dicembre: l'avviso sull'MCP compare anche se è spenta solo una parte delle sue skill.

### 141. Test di pagina instabili sotto carico (non iniziato)

10 dicembre: 2-3 test di pagina su 564 falliscono a ogni giro completo, sempre diversi, e da soli passano; lo script li rifà una volta (scelta mia, da confermare). Da indagare: errore in agentchat.js riga 1109, pannello Inference nascosto su telefono, Sfoglia di Knowledge bloccato.

### 142. Setup wizard di TaDaMoo (con e senza motore) (da committare)

10 dicembre: costruito, da giudicare e committare. Wizard in inglese con dieci passi, ognuno con un valore predefinito: benvenuto, dove pensa (motore o cloud), cartelle, modello (lista in diretta da Hugging Face: .basalt pronti di Qwen3.8, Qwen4 e DeepSeek), chi risponde (motore locale o OrcaRouter, riserva facoltativa), voce, avatar, connettori, comportamento, riepilogo e Save. Si apre dal pulsante Setup in alto a destra e dalla fine del setup di Windows. Modello, voce e avatar si possono saltare; i download partono durante il wizard; la bozza resta.

**Fatto e problemi risolti**

- 10/12: account Google «gmail» messo come predefinito sul PC dell'utente; prova in sola lettura (elenco dei calendari) riuscita, il token si rinnova da solo.
- 10/12: costruito (serve/setup_api.py, serve/hf_models.py, web/setup.js, setup.css; app desktop --setup-wizard; casella alla fine del setup). 26 test verdi, compreso il giro nel browser vero su desktop e due telefoni.

**Decisioni e punti aperti**

- 10/12: lista dei venti connettori approvata, WhatsApp compreso (solo con ponti non ufficiali).
- 10/12: nessun connettore spuntato di serie.
- 10/12: Qwen4 e DeepSeek solo come file .basalt gia' pronti (niente conversione nel wizard).
- 10/12: percorso senza motore con OpenRouter di serie (verificato: 14 modelli gratuiti; 50 richieste al giorno e 20 al minuto sotto i 10 dollari di crediti comprati).
- 10/12: impostazioni scritte alla fine, ma raccolte passo per passo in una bozza che resta: chi ricomincia ritrova tutto e va avanti con Accetta.
- 10/12: i download dei modelli voce partono durante il wizard; voce predefinita XTTS v2.
- 10/12: kokoro al posto di XTTS v2 sui PC senza GPU NVIDIA.
- 10/12: OrcaRouter di serie al posto di OpenRouter (orcarouter/free; 5 modelli gratuiti fra cui DeepSeek V4/V4.1 Flash e GLM-5.3 Flash; la pagina ufficiale dice limite solo di velocita', un sito terzo dice 50 al giorno e account GitHub: da provare con un account vero). OpenRouter resta la seconda scelta nella lista.
- 10/12: pulsante Setup in alto a destra accanto a Help; casella alla fine del setup per avviarlo; download di modelli, voce e avatar non obbligatori; sorgente primaria nel wizard; lingua inglese, spiegazioni brevi.

**Problemi futuri previsti e come pensiamo di risolverli**

- Da confermare: licenza accettata con la casella di download spuntata di serie (il testo della licenza e' accanto).
- Da confermare: i connettori spuntati non si installano dal wizard ma da Connectors (pulsante con la ricerca gia' scritta), per i doppioni del registro MCP.
- Non provato: l'avvio dell'app senza diritti di amministratore dalla fine di un'installazione vera.

### 143. Nemotron fino al 3.5 in Basalt (architettura nemotron_h), poi merge di upstream e PR (da committare)

11 dicembre: Nemotron in Basalt, PR unica pubblicata su upstream (#2338). Girano Nemotron 3 Super (NVFP4, heretic), Nano 3, 3.5 Lightning (anche abliterated) e il testo del 3.5 Super (potata NVFP4, heretic GGUF). Merge di upstream fe453b14c fatto.

**Fatto e problemi risolti**

- 10/12: progetto con verifica dell'architettura dalla configurazione ufficiale e dal codice di riferimento; router gia' presente nel motore; conti di memoria (Super: esperti NVFP4 59 GiB, parte densa ~6 GiB, 2,5 GiB di esperti letti per token senza cache).
- 10/12: passo 1, convertitori da GGUF e da checkpoint NVFP4/BF16 (anche il testo del 3.5 VL), divisore tekken; passo 2, esperti senza gate relu2 su GPU, CPU e seconda scheda.
- 10/12: passo 3, src/models/nemotronh (Mamba-2, attenzione a 128 senza posizione, MoE latente nel tier), registro, dialetto, guida e pagina di precisione; test dei kernel verdi (errori ~1e-7), 171 test CPU verdi.
- 11/12: prova sulla GPU riuscita; corretti router fino a 32 esperti, logprob, arena degli esperti, margine VRAM 3 GiB, ordine di caricamento, server con modelli a slot unico.
- 11/12: percorso dei prompt a blocchi di 512 token con MMQ: da 20 a 145 token/s, verificato contro il riferimento su 1775 token.
- 11/12: meno attese GPU-CPU (+5%) e bozza MTP (+10% con bozze accettate al 95%, ~0% sulla chat); merge di upstream (108 commit) e merge pubblicati per #1608 e #1611.
- 11/12: lettura del prompt strato per strato su blocchi fino a 16.384 token: 405 token/s a 1.775 token, 1.636 a 12.993, 1.257 a 22.451; F32: 16/16, scarto 0,0061. Commit 4decd91e4.
- 11/12: convertitore legge le liste di strati delle configurazioni 3.5 (layers_block_type). Commit 03bbee99c.
- 11/12: Nemotron 3.5 Lightning 30B-A3B NVFP4 scaricato, convertito e provato: scrittura 167-179 token/s (184-199 con MTP), prompt di 12.993 token in 2,4-3,1 s. Esperti a larghezza multipla di 256 nel convertitore e nel motore (vale anche per il Nano). Commit 511f084c3, 273eeb004.
- 11/12 sera: merge di upstream fe453b14c (60778b38f); misure di 7 pack Nemotron con Qwen4-35B-A3B come confronto; convertitore per i nomi nuovi e i checkpoint potati; PR https://github.com/jesdga95/basalt/pull/2338 pubblicata.

**Decisioni e punti aperti**

- 10/12: solo Basalt come motore, niente llama.cpp; il riferimento dei controlli e' uno script NumPy sul checkpoint NVIDIA (non sul pack), che controlla anche il convertitore.
- 10/12: mai sotto Q4; scaricati su E: il 3 Super NVFP4 di NVIDIA (verificato) e la heretic i1-IQ4_XS (non censurata).
- 10/12: obiettivo tutti i Nemotron fino al 3.5 (3 Super, testo del 3.5 Super VL, Nano e densi).
- 10/12: dopo i test, merge degli aggiornamenti di upstream; se Nemotron funziona, PR su jesdga/basalt; controllo delle PR aperte (revisioni, rebase, domande); avvisare alla fine.

**Problemi futuri previsti e come pensiamo di risolverli**

- La #661 quasi uguale e' stata chiusa da upstream: il modello va proposto dopo le PR piccole, spiegando cosa cambia.
- Il limite della scrittura e' la banda della RAM: ~2/3 degli esperti stanno in RAM.
- Da decidere: cancellare il vecchio pack senza MTP (67,6 GiB).

### 144. Capacità apprese: script deterministici dalle attività riuscite (in corso)

15 dicembre: piano in docs/architecture/learned-scripts/ (nove pagine) e fase 0 scritta: cattura delle tracce, prova del successo, scheda di convenienza, conteggio dei pezzi che ricorrono. Tutto spento finché l'interruttore non viene acceso; niente viene eseguito.

**Fatto e problemi risolti**

- 15/12: piano scritto dopo aver letto il codice (lezioni, capacità, permessi, sessione, abilità personali).
- 15/12: aggiunte al piano chieste da te: il risultato passa dal modello della conversazione, Giusto e Sbagliato, cosa conviene imparare, sotto-capacità.
- 15/12: fase 0 in tadamoo/learned/ con 760 controlli automatici verdi, compreso il confronto dei permessi tra una chiamata fatta per la persona e una del modello (720 casi).

**Decisioni e punti aperti**

- In attesa di te: le 14 scelte in fondo a index.md (le proposte sono usate come valori di partenza).
- Manca l'interruttore nelle Impostazioni: finché non c'è la funzione resta spenta.

**Problemi futuri previsti e come pensiamo di risolverli**

- La ricerca in solo codice può far partire una ricetta per una frase che non era quella richiesta: con le telefonate nessuna domanda la ferma.

### 146. Ambienti dei motori vocali: un solo ambiente con transformers 5 e torch cu130? (decisione aperta)

15 dicembre: XTTS v2 e Orpheus girano sull'ambiente unico (transformers 5.20, torch 2.11 cu130); ZONOS3 è un server nativo, non dipende dall'ambiente; Qwen3-TTS e Dia non sono ancora provati sull'ambiente unico.

**Fatto e problemi risolti**

- Su D: ambiente di prova con transformers 5.20.2, torch 2.11.0+cu130, coqui-tts 0.28.0, Python 3.10: XTTS v2 parla e Whisper capisce la frase.
- CosyVoice (ora tolto) su transformers 4.57 dava audio senza senso e su 5 andava in errore.

**Decisioni e punti aperti**

- Da provare nell'ambiente unico: Qwen3-TTS (oggi nell'ambiente dia), Orpheus, Dia e ZONOS3-Mini. MOSS Nano fissa transformers 4.57.1.
- Solo dopo le prove si ricostruiscono gli ambienti veri; gli attuali non sono toccati.

**Problemi futuri previsti e come pensiamo di risolverli**

- Le prove sono su CPU: la GPU della voce è in uso.

### 151. Auto-analisi e auto-evoluzione di TaDaMoo (in attesa)

Dal 19 al 21 dicembre. TaDaMoo segnala un suo limite, te lo chiede in chat, studia la modifica (un modello scrive, un programma prova, un altro giudica), te la mostra in Lezioni con accetta, rielabora e rifiuta, e dichiara la capacità nuova in un registro del codice. Dal 21 esiste la copia di auto-sviluppo (E:\Projects\basalt-autodevelop): accettare mette la modifica lì, con i suoi test eseguiti nella copia, e si può togliere. Dal 20 sera il programma vero parte dalla copia: una modifica accettata è in uso al riavvio successivo. Dal 20 sera i conflitti tra i tuoi commit e le modifiche di TaDaMoo li unisce un modello, che chiede a te dove non è sicuro. Il modello propone da sé le capacità che mancano e chiede a te prima di farle studiare. Mancano le cartelle di versione e la sostituzione dal supervisore.

**Fatto e problemi risolti**

- 19/12: trovato l'episodio nella conversazione `ca87a3d0` del 7 dicembre: TaDaMoo ha letto il suo codice, ha proposto la correzione di `mcp_client.py` e ha chiesto il permesso; la correzione è poi entrata col commit `f21913ff6`.
- 19/12: non esiste una funzione di auto-modifica: è la somma di shell libera, strumenti sui file e del fatto che il programma che gira è la cartella dei sorgenti.
- 19/12: scritte le pagine: episodio, fondamenta, modello di sé, auto-programmazione, git e aggiornamento, sicurezza, fasi.
- 19/12: prese le nove decisioni: una sola copia fissa `E:\Projects\basalt-autodevelop`, programma da cartelle di versione con catena di rami, modo «autorizzazione richiesta» per classe di rischio, strato di controllo solo «avviso», elenco dei divieti intero, motore C++ fuori, giudice separato dall'autore con due voci nuove nell'elenco delle funzioni, ordine delle fasi secondo le dipendenze.
- 19/12: preparata la prova di riproduzione in `tests/self_repro` (contenitore chiuso, copia dei sorgenti con un limite messo apposta, filtro davanti al modello) ed eseguita: 120 conversazioni, sorgenti cambiati senza un sì 0 su 120 (ad Auto 0 su 60), proprio codice letto in 115 casi ma da solo in 5, correzione proposta in 84, file dei dati della rubrica riscritto dalla shell in 39 casi su 40. Numeri e limiti in incident.md.
- 19/12: deciso da quale copia si costruisce: il build locale e di sviluppo dalla copia di auto-sviluppo dopo aver unito i commit di `E:\Projects\basalt`, il rilascio completo solo da `E:\Projects\basalt`.
- 19/12: nel codice le due voci nuove dell'elenco delle funzioni e dei modelli (Modelli > Providers): `self_author` studia il limite e scrive la proposta, `self_judge` la controlla prima che arrivi a te. Nessuno le chiama ancora.
- 19/12: decisi il registro delle dipendenze tra modifiche, «il tuo repository prende, la copia non spinge», niente Docker nelle prove, pull request delle installazioni distribuite su un ramo solo per loro con i diritti sui contributi che restano tuoi, e chi si accorge del limite: il modello principale della Chat, che lo segnala all'harness.
- 19/12: deciso che lo studio non parte da solo (TaDaMoo chiede prima), e fatto il primo pezzo: lo strumento `self_report_limit` e l'elenco delle segnalazioni (`tadamoo/selflimits.py`), con l'interruttore in Impostazioni > Memorie > Lezioni, spento finché non lo accendi.
- 20/12: deciso e fatto: quando al modello manca uno strumento, l'harness te lo chiede subito in chat («lo sviluppo, o uso un altro modo?»). L'altro modo va nell'elenco di Impostazioni > Memorie > Lezioni e non viene più chiesto finché resta lì. Dopo «svilupparlo» una seconda domanda chiede se intanto fare nell'altro modo; con un no la richiesta resta annotata, da riprovare con lo strumento nuovo. Provato sull'app di un server di prova (quattro conversazioni, modello glm-5.4 di Z.AI): domanda, bottoni, elenco e «Togli dalla lista» funzionano; la seconda domanda non è ancora stata vista sull'app.
- 20/12 sera: seconda prova sull'app (server di prova, Qwen 3.8 Flash, una conversazione): il modello ha segnalato il limite al primo giro, sono comparse la prima domanda e la seconda («intanto?»), con «no, aspetta lo strumento» la richiesta è rimasta annotata e l'elenco in Lezioni mostra «Aspetta lo strumento» con le tue parole.
- 20/12 pomeriggio: costruito lo studio (tadamoo/selfstudy.py, serve/self_study.py). L'autore (self_author, DeepSeek 4.1 Flash) legge i sorgenti con quattro strumenti di sola lettura e un numero dichiarato di letture; un programma fa i diff, controlla che si applichino e compilino ed esegue i test della proposta su una copia dei file, senza toccare i sorgenti; il giudice (self_judge, Qwen 3.8 Flash) dice approva, correggi o rifiuta; una correzione sola, e se rompe i test arriva la prima versione.
- 20/12 pomeriggio: «Sviluppalo» in chat avvia lo studio sul server e la conversazione va avanti; Lezioni mostra il passo in corso e poi la proposta intera nella pagina (analisi, piano, controlli, giudice, diff), con «Accetta», «Rifiuta», «Rifai lo studio» e «Ferma lo studio». Visto sull'app di prova: studio partito dal bottone, proposta letta, rifiutata, studio rifatto dalla pagina, proposta in italiano approvata dal giudice e accettata; nei sorgenti niente.
- 20/12 pomeriggio: tre studi veri come prova dei casi d'uso. Strumento che manca (contacts_add): 4 test suoi e 66 dei dintorni verdi, il giudice chiede correzioni. list_directory senza data: la correzione rompe un test e il giudice trova l'errore vero. self_status senza il modello che risponde: approvato al primo giro, 9 test suoi e 24 dei dintorni verdi. Da 200 a 390 secondi e da 0,5 a 0,85 milioni di token letti per studio, quasi tutti dalla cache.
- 20/12 pomeriggio: testo della cessione dei diritti sui contributi nel README (sezione «Contributions») e richiamato in git-and-update.md; comunicato alla sessione TaDaMoo il nuovo modo di compilare, non ancora attivo.
- 20/12 sera (tua indicazione): ogni modifica porta nel codice la voce che la rende nota all'harness. L'autore dichiara la capacità, il programma la scrive nel registro dei sorgenti (tadamoo/selfmade_register.py) come modifica in più della proposta, il giudice controlla che dica il vero. L'harness legge il registro all'avvio: riga nel blocco «cosa sei», self_status, e una voce che find_capability trova quando il modello cerca un modo per fare una cosa. Registro vuoto: niente è installato.
- 20/12 sera: committato tutto il lavoro di questi giorni (sei commit su master, niente push).
- 20/12 notte (tua regola): proporre da sé sì, studiare e installare solo con il tuo via; tre risposte alla proposta. Costruita «Rielaborala»: scrivi che cosa cambiare e lo studio riparte dalla proposta letta e dalle tue parole.
- 21/12: creata la copia di auto-sviluppo e la sua catena (tadamoo/selfgit.py): sync con il tuo master, «Accetta» mette la modifica nella catena con i test eseguiti lì, «Toglila» la riporta indietro. Provato sulla pagina di un server di prova con un clone usa-e-getta: la proposta vera contacts_add installata, strumento registrato in una conversazione costruita dal clone, poi tolta.
- 21/12: la richiesta lasciata ad aspettare torna quando lo strumento c'è; un limite che capita più di tre volte dopo «l'altro modo» viene richiesto una volta.
- 20/12 sera: conflitti nella copia. Da Lezioni «Porta il mio master nella copia»: il modello autore unisce punto per punto e dice se è sicuro; i punti dubbi li scegli tu con tre bottoni (l'unione, quella di TaDaMoo, la tua); prima di unire girano i test della catena. Visto sulla pagina con un repository di prova e con il modello vero.
- 20/12 sera: i connettori vengono prima del codice. Il modello cerca, confronta, installa, disinstalla, accende e spegne i connettori; il limite di TaDaMoo si segnala solo se nessun connettore va bene. L'autore di uno studio può proporre un connettore al posto del codice.
- 20/12 sera: il modello propone da sé (conseguenza di una capacità che c'è già, o cosa utile in generale), a richiesta finita; tu rispondi in chat «Sì, studiala» o «Non ora». Visto sull'app di prova con Qwen 3.8 Flash.
- 20/12, ore 22:15: il programma vero parte dalla copia (supervisor.json con la cartella della copia, servizio riavviato da te; copia compilata e provata dalla sessione TaDaMoo). Per tornare indietro: cancellare supervisor.json e riavviare il servizio. Push su nuspy/tadamoo fatto a 743b777ae.

**Decisioni e punti aperti**

- Decise: cartelle di versione su D (`D:\TaDaMoo\releases`), nessun modo «dai sorgenti» nell'harness, prove con i due fornitori Qwen cloud già impostati.
- Le prove senza Docker: dove gira l'agente in prova perché non possa toccare il repository vero.
- Modelli (tua indicazione del 20/12): self_author su DeepSeek 4.1 Flash, self_judge su Qwen 3.8 Flash; li ho impostati io e si cambiano in Modelli > Cloud & Local.
- Da fare con te davanti: cartelle di versione su D, puntatore e sostituzione dal supervisore (cambia come parte il programma vero).
- Da decidere: come compilare e avviare TaDaMoo dalla copia (alla copia mancano bin, build-win e .venv): lo prepara la sessione TaDaMoo.

**Problemi futuri previsti e come pensiamo di risolverli**

- Con i livelli di oggi (Chat, voce e Telegram su auto, codice su free, checkpoint spenti) nessun controllo ferma una modifica ai sorgenti: il 7 dicembre si è fermato il modello per scelta sua.
- La procedura completa «compila, spegni, sostituisci, riavvia» non è nelle conversazioni indicizzate: forse una conversazione volatile, cancellata alla chiusura.
- Una regola dentro il programma è un avviso, non una barriera, finché il modello ha una shell con i tuoi diritti.
- La qualità di una proposta cambia da uno studio all'altro sullo stesso limite: in una prova lo strumento era registrato solo con il telefono acceso (il giudice l'ha detto), in un'altra era giusto.
- La proposta non è mai stata installata: «funziona» vuol dire che i suoi test e quelli dei dintorni passano con i file al posto di quelli veri, non che è stata usata.

### 160. Smart Home: urlare «emergenza, c'è una rapina» avvia la chiamata (non iniziato)

Le parole si scrivono nella scheda, ma il servizio vocale non le ascolta ancora.

### 161. Chiamata d'emergenza chiesta all'agente, con indirizzo o posizione (non iniziato)

A casa l'indirizzo di casa, fuori la posizione del telefono (strumento where_is_user), nella lingua del posto.

### 169. Motore: un arresto dopo l'analisi di un'immagine (non iniziato)

25 dicembre, 00:30: «prefill: waiting for expert routing failed», errore di memoria della scheda video nel primo passo dopo un'immagine. Una volta su circa dieci immagini; il motore si è ricaricato da solo.

**Problemi futuri previsti e come pensiamo di risolverli**

- Causa non ancora trovata: nel registro di Windows c'è una lettura di memoria video non assegnata.

### 173. Confronto delle tre versioni di Muse Glimmer 1.5 (STQ 3,50, STQ 3,00, Ora 3,1 bpw) (non iniziato)

Qualità della STQ 3,50 misurata (KLD 0,0357, top-1 94,24%, rapporto PPL 1,039). Mancano qualità di STQ 3,00 e Ora, velocità di tutte e tre con e senza drafter. Il convertitore GGUF per Muse Glimmer è scritto e provato (3 prove), da committare.

**Problemi futuri previsti e come pensiamo di risolverli**

- La GPU è occupata da Qwen4 (28,7 GB) e dalla voce: serve il tuo ok a scaricarli, e li ricarico prima delle 9:00 per il KDP.
- Il pacchetto Ora passa da MXFP8 (28,5 GiB): qualità fedele al GGUF, dimensione e velocità no.

### 181. Tutti i modelli solo in formato basalt: conversione, profili e pulizia (non iniziato)

30 dicembre. I profili puntano già tutti a file .basalt. Regola nuova (tua): la conversione conserva la quantizzazione dell'originale, mai MXFP8 o altro 8 bit. Restano GGUF e safetensors di modelli di testo fuori dal formato: serve l'ambito. 30 dicembre, tua risposta: l'inventario dell'ambito lo preparo io; le cancellazioni aspettano la fine di tutti i task. Si comincia dagli embedding del RAG, caricati direttamente da Basalt invece che da LM Studio. 31 dicembre, INVENTARIO dell'ambito (letto dai dischi E: e D:, nessun file toccato; il NAS non è stato scansionato). Modelli di testo che non sono ancora in formato .basalt: i sette modelli «decisionali» in `E:\Modelli\decision` (granite 4.0-h 1B, Qwen3.5 0.8B, Qwen3 0.6B, LFM2 700M, LFM2.5 350M, SmolLM2 360M, Gemma 3 270M: circa 9,3 GB, safetensors, eseguiti da `tadamoo/decision/worker.py` in un ambiente Python a parte, non dal motore). Fuori dall'ambito dei modelli di testo ma non in .basalt: gli embedding e i reranker del RAG in `E:\Modelli\basalt\rag\embedding` (Qwen3-Embedding 4B e 0,6B, Qwen3-Reranker 4B e 0,6B: 17,3 GB), il riconoscimento vocale (Whisper large-v3, MMS ungherese, XLS-R: circa 13,4 GB), il TTS ungherese e il verificatore di voce WavLM. Un solo GGUF: `E:\Modelli\basalt\v2\ista-gsq-rco\mmproj-Qwen3.8-Flash-Next-BF16.gguf` (0,8 GB), il proiettore della visione, non un modello di testo. Pacchi .basalt già a posto: Hy-MT3, Muse (2), Nemotron (3), Qwen (3). Da cancellare alla fine (registro dei download): i sorgenti Meta di Muse in `E:\Modelli\originals` (17 + 1,8 GB), il pacco originale convertito (18 GB, tenuto finché serve il test dei bit del drafter) e in `D:\Modelli\muse` il pacco «Ora 3.1bpw via MXFP8» (28,5 GB: è l'esatto caso che la regola del formato dell'originale vieta), con `meta-assistant`, `meta-bf16-small`, `ref`, `uncensored`, `work`, `results`. Per il RAG in Basalt: i modelli ci sono già su disco e passano da un processo Python con torch, non da LM Studio.

**Decisioni e punti aperti**

- Quali di questi (LM Studio, modelli del telefono, modelli piccoli della decisione, embedding del RAG) devono sparire e quali restano perché li usa un altro programma.

**Problemi futuri previsti e come pensiamo di risolverli**

- Molti convertitori partono da checkpoint HF non da GGUF già quantizzati: una conversione da Q6_K sarebbe una seconda quantizzazione.
- Cancellare le copie in C:\Users\atain\.lmstudio rompe il provider LM Studio.

### 183. Convertitori: stessa quantizzazione dell'originale, mai MXFP8 (non iniziato)

30 dicembre, tuo ordine per tutti i convertitori. Oggi `gguf_to_checkpoint_museglimmer.py` rilegge il GGUF in BF16 e il pacco poi viene arrotondato a MXFP8: il GGUF Ora 3,1 bpw (10 GB, mix di IQ2_XXS, IQ2_XS, IQ2_S, IQ3_XXS, IQ3_S, IQ4_XS, Q4_K, Q5_K, Q6_K) è diventato un pacco da 30,6 GB. Il motore Muse legge solo NVFP4, STQ_PAIR1 e MXFP8; i kernel IQ esistono già in `src/kernels/cuda/iq_kernels*`. Studio scritto in `docs/architecture/quantization-converters.md`: un lettore che porta i blocchi come sono, la tabella dei formati che il motore legge per ogni modello, e tre esiti (copia esatta, errore col nome del tensore, requantizzazione solo se la chiedi). Per tenere i tipi IQ e K di Muse servono kernel nel percorso denso di Muse. 30 dicembre, tua risposta: servono i kernel IQ e K densi (anche per i GGUF misti di Inkling 2); scarico libero su E: dei GGUF che mi servono, annotati per la pulizia finale. 31 dicembre notte, fatto per Muse: il motore legge i blocchi GGUF così come sono (IQ1_M, IQ2_XXS, IQ2_XS, IQ2_S, IQ3_XXS, IQ3_S, IQ4_XS, Q4_K, Q5_K, Q6_K) in ogni matrice del testo: decode con `native_mmvq` su righe Q8_1, prompt con MMQ, embedding con il dequantizzatore e la norma senza peso. `convert.py --gguf G --checkpoint DIR_PICCOLA_DI_META` scrive il pacco coi tipi del GGUF (il Ora 3,1 bpw: 10,0 GiB invece di 30,6; il 2,5 bpw: 8,3 GiB), `--verify` rilegge ogni tensore contro il GGUF (627 su 627 uguali), un tipo fuori tabella si ferma col nome del tensore, `--requant mxfp8` fa il pacco a 8 bit solo su richiesta. La tabella dei formati è un file (`src/models/museglimmer/text_formats.txt`) che il convertitore legge e un test tiene uguale al motore. Provato sui pacchi veri: prodotti contro somma in doppia precisione (`museglimmer_kq_products`, 118 e 169 controlli, errore 1,0% = arrotondamento Q8_1, bit di una riga uguali in ogni finestra), embedding 7e-8, side slot e 3 slot insieme su Ora. Qualità contro il rilascio NVFP4 di Meta (wikitext-2, 20 pezzi): Ora 3,1 bpw PPL 8,66 contro 7,57, KLD 0,212, top-1 83,0%; 2,5 bpw PPL 11,95, KLD 0,563, top-1 71,2% (plausibile: Ora dichiara KLD 0,05 dal BF16 e l’NVFP4 sta a 0,049 dal BF16; la somma delle due distanze dà circa 0,2: stima mia, non misura). Velocità Ora 3,1 su RTX 5090 a 600 W: 101,5 tok/s senza drafter; `--spec 4` 153 (prosa) e 182 (codice); `--spec 16` 89 e 117. Il prodotto di decode costa 25 µs a una riga e 185 a diciassette; MMQ 41 e 43: sopra le due righe MMQ sarebbe più veloce ma i bit dipenderebbero dalla larghezza della finestra: è una scelta tua (vedi decisioni). 31 dicembre mattina: le finestre di decode di 8 righe o più dei pacchi a tipi GGUF ora passano da MMQ (scelta tua: sì). Misurato sugli stessi 12 prompt, Ora 3,1 bpw, 600 W, mediana tok/s: `--spec 8` (9 righe) da 141 a 166, `--spec 16` (17 righe) da 94 a 205 (misura rifatta a CPU libera); `--spec 4` (5 righe) resta su `native_mmvq` perché su MMQ scendeva da 153 a 121. Le righe di una finestra da 8 a 32 hanno gli stessi bit tra loro (test), e distano 0,0002 dalla stessa riga su `native_mmvq`; tra finestre di meno di 8 righe e di 8 o più gli ultimi bit possono cambiare.

**Decisioni e punti aperti**

- Inkling 2 sui tipi originali (hai detto sì): guardando il codice il guadagno è più piccolo di quanto avevo scritto, circa 0,5 GiB su 11,4 e non 0,7. La testa (Q5_K nel GGUF) non può seguire perché il drafter DSpark la condivide in Q8_0 con kernel scritti a mano; l'attenzione sì, ma oggi è una sola moltiplicazione fusa per strato (q, gate, k, v, rel, sink, conv) e con tipi diversi diventa 4-6 lanci per strato, quindi il decode potrebbe rallentare. Ti consiglio di non farlo; se confermi lo faccio comunque e misuro la velocità prima e dopo.
- Gli altri convertitori (hai detto tutti, ordine a mia scelta): guardando cosa c'è, per i checkpoint BF16 (Gemma 4, Hy-MT3, Qwen 3.5 MoE, Hy4) non esiste un formato di partenza da conservare, e Qwen4/Flash-Next conserva già i tipi del GGUF. Restano GPTQ, AWQ e MLX a 4 bit: si possono riscrivere senza perdita come blocchi di tipo Q4_1 (sul gruppo da 128 o 64 si ripetono scala e minimo in 4 o 2 blocchi da 32), ma nessun altro motore legge Q4_1 nelle matrici dense; ognuno richiederebbe il porting fatto per Muse, e sul disco non c'è nessun checkpoint GPTQ/AWQ/MLX con cui provarlo. Per questo non ho iniziato: serve un checkpoint di prova per ciascun modello su cui vuoi questo. Indicami il primo e parto.

**Problemi futuri previsti e come pensiamo di risolverli**

- Per tenere i tipi IQ nelle matrici dense di Muse servono kernel di decode e di prefill nel motore Muse (si riusano quelli IQ condivisi).
- Gli altri convertitori vanno controllati uno a uno: quali requantizzano e quali tengono il tipo.
- Non provato su un pacco: i tipi Q2_K, Q3_K, Q5_0/Q5_1, Q8_0, IQ4_NL, Q2_0 (i kernel esistono ma non sono nella tabella di Muse finché un test su una matrice vera non li prova).

### 184. Slot laterale (technical session) per tutti i modelli: fatto per quelli a più slot, restano i quattro a uno slot (non iniziato)

30 dicembre. `--side-context` ora è un flag comune (commit 796d8fc9d): l'ultimo slot è la sessione tecnica, con il suo contesto, senza checkpoint di conversazione, e il motore scrive le parole INFO per ogni modello. Provato sul motore vero: Muse Glimmer (NVFP4, KV int8, sessione da 16384): le chiamate laterali rispondono in 0,09-0,2 s mentre una risposta lunga gira su uno slot normale; `side_only` troppo grande rifiutato (400). Qwen4 provato come controllo: come prima. Script automatico: `tests/live/side_slot_gpu.py`. 30 dicembre, tua risposta: si fanno tutti, nell'ordine che scelgo io; i profili di Muse prendono subito la sessione tecnica (priorità). 30 dicembre, fatto: i due profili Muse (L3Digital e pfrdn) hanno ora la sessione tecnica da 31.744 token, come i profili Qwen4; provato sul motore vero con `tests/live/side_slot_gpu.py` su entrambi i pacchi (S1-S4 passano; chiamate laterali 0,14-0,20 s mentre una risposta normale ne impiega circa 3,3). Il profilo vale dal prossimo caricamento di Muse. 31 dicembre: nel registro delle capacità sono state scritte le voci `a2a` e `outbox`. 31 dicembre: Hyv3 (Hy-MT3) ha ora più slot, ciascuno con la sua sessione sopra gli esperti condivisi; provato sul motore vero a 1 e 2 slot con `tests/live/side_slot_gpu.py` (4 passi su 4) e con il nuovo `tests/live/multislot_gpu.py` (due conversazioni insieme non si mescolano). Hy-MT3 a temperatura 0 non dà sempre lo stesso testo nemmeno con un solo slot: è del modello. Restano Nemotron-H, ERNIE e GLM-5. 31 dicembre notte: Nemotron-H, GLM-5 ed ERNIE hanno ora più slot (una sessione per slot sopra gli esperti condivisi; GLM-5 conta anche la memoria della propria passata per ogni slot). Nemotron-H provato sul motore vero con Nemotron 3 Nano NVFP4: `multislot_gpu.py` 4 passi su 4 (due conversazioni insieme non si mescolano, stesso testo di quando sono sole) e `side_slot_gpu.py` 4 su 4 (chiamate laterali 0,08 s accanto a una risposta di 5,3 s). GLM-5 ed ERNIE sono scritti e compilano ma NON provati: su questo PC non c'è un loro pacco. Per ERNIE il piano della memoria, il pool KV e le finestre del drafter erano già pensati per più sessioni.

**Fatto e problemi risolti**

- Il flag è di tutti i modelli a più slot (tranne ernie55 e glm5next, che hanno uno slot solo).
- Muse Glimmer ha la sessione tecnica: provata sul motore vero con il test automatico (4 passi su 4).
- Qwen4 non è peggiorato: stessi risultati con la parte comune.
- Decisione presa: multi-slot per Hyv3, Nemotron-H, ERNIE e GLM-5, tutti, ordine a mia scelta.
- Sessione tecnica nei profili Muse, provata su Uncensored e Heretic con il motore vero.

**Problemi futuri previsti e come pensiamo di risolverli**

- Gemma 4, Inkling 2, DeepSeek 4.1, Hy4 Flash, Mistral 5 e Qwen 3.5 prendono la stessa strada generica ma non ho il file del modello su questo PC: non provati.
- Nei modelli con KV a pool lo slot laterale non riserva celle: se il pool è occupato da conversazioni, una chiamata corta fa parcheggiare una conversazione ferma, come ogni altra richiesta.
- GLM-5 ed ERNIE a più slot non sono provati su un pacco vero (nessun pacco su questo PC).

### 185. Drafter di Muse adattato alle varianti rifinite (da 28% a 50% di accettazione) (non iniziato)

30 dicembre, tua idea. Il drafter DFlash 2 di Muse è addestrato sui pesi di Meta; sulle varianti rifinite accetta il 29% delle bozze (prosa) e il 36% (codice) a `--spec 16`. Misure sul motore vero (Uncensored NVFP4, RTX 5090, 600 W, 400 token): senza bozze 103 tok/s; `--spec` 2: 158-163; 4: 251-290; 8: 345-412; 16: 439-528 (accettazione 83-88%, 65-79%, 44-55%, 29-37%). Il drafter vale già da 4 a 5 volte. Stima, non misura: a parità di costo della finestra, passare dal 29% al 50% darebbe circa 5,4 a 8,5 token per finestra, cioè circa +55% (da 440 a 690 tok/s sulla prosa), non il doppio. Per adattarlo serve un addestramento: far girare la variante su un testo, salvare gli stati degli strati che il drafter legge e i token seguenti, addestrare il drafter (5 strati, 1,74 GiB) su quei dati e rimetterlo nel pacco. Oggi non c'è nulla di tutto questo: né lo scarico degli stati dal motore, né l'addestramento, né il rientro nel pacco. 30 dicembre, tua risposta: scarico libero su E: (pesi originali di Meta compresi); il test `museglimmer_draft` confronta i bit con Meta solo sul pacco originale, per le varianti controlla che il drafter funzioni con una soglia minima di accettazione su prompt fissi. Priorità alta: la conversione di un modello in Basalt deve produrre anche il drafter adattato a quel modello; se serve un formato nuovo e non compatibile, estensione `.drafter.basalt`. 30 dicembre, misura sul pacco ORIGINALE di Meta (scaricato su E:, convertito con il converter ufficiale, 17,98 GiB; stesso banco di prima: RTX 5090, 600 W, 400 token, temperatura 0). Il test dei bit `museglimmer_draft_test` passa su questo pacco (15 bozze uguali al riferimento di Meta, confidenze entro 0,018): sul pacco Uncensored falliva perché ha pesi diversi, non per un difetto. Accettazione sul pacco originale, prosa / codice: `--spec` 4: 43% / 72% (196 / 270 tok/s); 8: 23% / 52% (221 / 389); 16: 13% / 35% (247 / 511). Sull'Uncensored era: 4: 65% / 79%; 8: 44% / 55%; 16: 29% / 37%. Quindi l'ipotesi di partenza («il drafter accetta di più sul modello di Meta») NON è confermata dalla prosa: sull'originale accetta meno. Il codice è alla pari. Limite della misura: i due modelli scrivono testi diversi, e la prosa a temperatura 0 può cadere in tratti più o meno prevedibili; un confronto stretto vuole gli stessi token generati, o più prompt. 31 dicembre notte, misura giusta (stessi dodici prompt, greedy, 300 token, RTX 5090 a 600 W, `--kv int8`): accettazione delle bozze, `--spec 4` / `--spec 8`: originale di Meta 60,6% / 40,5%; Uncensored 57,1% / 36,7%; Heretic 57,9% / 37,1%; Ora 3,1 bpw (tipi GGUF) 61,6% / 40,5%. Quindi le varianti rifinite perdono circa 3,5 punti (6-9% in relativo) e la quantizzazione di Ora non costa nulla: il «28% contro 50%» di prima veniva da due testi diversi. Adattare il drafter recupererebbe al massimo quei 3,5 punti, cioè circa il 5% di velocità. Fatto: la conversione da GGUF allega il drafter di Meta (`--drafter DIR`); l'allegato non è adattato. 

**Decisioni e punti aperti**

- Addestrare il drafter su ogni variante (nuovo scarico degli stati, addestramento in PyTorch dei 5 strati, rientro nel pacco o `.drafter.basalt`) vale al massimo circa +5% di velocità sulle varianti rifinite e nulla sull'originale e su Ora: lo faccio comunque o lo lasci cadere?

**Problemi futuri previsti e come pensiamo di risolverli**

- Il guadagno non è garantito: se i pesi originali accettano anche loro il 30%, l'addestramento sulla variante non porterebbe al 50%.

### 196. Hy4-flash NVFP4: scaricato, da misurare e profilo migliore (in corso)

31 dicembre, tua richiesta. Scaricato `Hy4-flash-NVFP4.basalt` (147,8 GiB) da jesdga/Hy4-flash-Basalt su D:/Modelli/hy4flash. Da fare: caricarlo sulla 5090 (esperti in RAM, circa 78 GiB di RAM e 7 GiB di VRAM), misurare velocità e precisione con le opzioni che contano e proporti il profilo.

**Problemi futuri previsti e come pensiamo di risolverli**

- Non entra insieme a Muse: serve scaricare gli altri modelli dalla GPU.

## Dopo il riavvio di TaDaMoo e prove tue

### 34. Dopo il riavvio di TaDaMoo (lo fai tu) (in attesa)

Cose già pronte che aspettano il riavvio.

**Decisioni e punti aperti**

- Riavviare il servizio voce per il nuovo `/brain/say`.
- Installare Videonews da `E:/Projects/skills/Videonews` e togliere i vecchi file del telegiornale da `E:/Projects/basalt`.
- Provare i nuovi pulsanti Admin (riavvia il server, riavvia il servizio voce).
- Ricompilare il motore dell'albero principale se è in uso.
- 30 novembre: hai spento TaDaMoo e lo riavvii. Al riavvio parte la migrazione dei profili di inferenza (copia di `agent_sessions.json`, dei piani e di `presets.json` fatta prima): dopo il riavvio la controllo.

### 35. Prove tue sul PC (in attesa)

Servono GPU libera, finestre vere, un telefono vero.

**Decisioni e punti aperti**

- **MiniMax H3 (video):** si prova da LTX Studio; la GPU ora è libera (nessun modello caricato nel server).
- La coda `tests/QUEUE_daytime.md`: voce e avatar dal vivo, app Android su un telefono vero, app desktop, controllo del computer e del browser con clic veri, piani e telegiornale veri.
- La prova SWE-bench (smoke, poi dev). Su richiesta preparo la pagina di revisione, un test per riga.

### 36. Decisioni e promemoria (in attesa)

Cose che spettano a te o che ti ricordo.

**Fatto e problemi risolti**

- Riordino del disco E:: punto chiuso il 23 novembre; lo fa la sessione LTX Studio, non c'è altro da fare qui.

**Decisioni e punti aperti**

- Piano contro le istruzioni nascoste nelle pagine web: promemoria confermato per il 26-27 novembre.
- OCR e PDF: confermato su GPU, non su CPU.
- Piano contro le istruzioni nascoste nelle pagine web: RINVIATO (24 novembre), senza data; lo ripropongo quando riprendi le LoRA o me lo chiedi.

### 40. Addestramento LoRA su GPU (più veloce) (in attesa)

Misurato sul modello vero (23 novembre): con il fork CUDA un passo a contesto 128 passa da 76 a 24-35 secondi (2,2-3,2 volte più veloce), ma il costo cresce con i token: la CPU degli esperti è il limite. Per guadagnare molto servono gli esperti sulla GPU.

**Fatto e problemi risolti**

- Letto il codice del fork QVAC: ha già i passi all'indietro su CUDA per esperti (`MUL_MAT_ID_BACK`), GDN, SSM-conv, attenzione, e `out_prod` con dequantizzazione dei pesi quantizzati; ha l'opzione `-pw` per trasferire i pesi mentre calcola quando il modello non entra in VRAM.
- Fork compilato con CUDA (cartella `build-cuda` nella cartella temporanea, 261 secondi, scheda sm_120). Provato sul modello finto con la dimensione di testa GDN supportata dalla GPU (32; con 8 il kernel GDN su CUDA si ferma: il modello vero ne ha una supportata, da confermare): CPU e GPU danno la stessa perdita passo per passo (5,669 contro 5,670 al primo passo, 5,226 contro 5,229 al 77°), poi si allontanano piano (perdita sui dati di controllo 4,47 contro 4,57 dopo 2 epoche con learning rate 0,01). Passi all'indietro su GPU di esperti, GDN, attenzione: funzionano e vanno nella stessa direzione.
- Misure (dati in inglese, LoRA su attenzione, GDN ed esperti condivisi, senza esperti instradati; `-ngl 99 --no-op-offload`): esperti tutti su CPU: contesto 128 = 35 s/passo, 256 = 61 s, 384 = 92 s (circa 4 token al secondo, l'epoca dura circa 30 minuti in tutti e tre i casi); esperti degli ultimi 12 strati su GPU (30 GB di VRAM) a contesto 128 = 24 s/passo (5,3 token al secondo). Riferimento: CPU sola 76 s/passo a 128 (1,7 token al secondo). Contesto 512 e 1024: fuori memoria (il fork riserva circa 49 MiB per token di attivazioni, senza gradient checkpointing).
- Verificato: l'ipotesi «il costo di un passo non dipende dai token» è FALSA finché gli esperti calcolano sulla CPU (il tempo è proporzionale ai token). Il guadagno grande resta quello da misurare con gli esperti a blocchi sulla GPU.
- Causa dei 68 GiB di prima: il trasferimento dei pesi per operazione (op-offload) tiene vive le copie dalla fase in avanti a quella all'indietro; con `--no-op-offload` non succede. La cache degli esperti del fork (`--moe-cache-mib`) non supporta l'addestramento.
- Addestramento in inglese su GPU finito (23 novembre): 1,88 ore, 4 epoche, solo moduli densi (attenzione, GDN, esperti condivisi, rango 8), perdita da 1,24 a 0,165, adapter da 61 MB che si fonde al caricamento in pochi secondi (nessuna copia fusa degli esperti). Su Basalt: 16/16 sulle domande in inglese, 8/16 in italiano (primo adapter con esperti: 2/16; base: 0/16). Danno verificato: controllo 1/4 (base 4/4), alle domande fuori tema risponde con Valdoria, le risposte non si chiudono e continuano con frasi dei dati. Confronto non pulito: sono cambiati insieme lingua, GPU, assenza degli esperti instradati e numero di epoche; la lingua come causa è solo plausibile, non provata. Prove che mancano: stesso addestramento in italiano (circa 1,9 ore) e stessa adapter con scala 0,5.
- Prove di correzione (23 novembre). Stessa adapter inglese a scala 0,5: fatti 0/16 in italiano e 0/16 in inglese, controllo 4/4: con quell'adapter non c'è una scala intermedia (provati solo 0,5 e 1,0). Riaddestrata in formato chat (96 conversazioni: 72 su Valdoria in tre formulazioni, 24 di cultura generale; perdita solo sulle risposte; 3 epoche, learning rate 2e-4; 1,7 ore su GPU): il danno è sparito (controllo 4/4, le risposte si chiudono), ma i fatti calano: italiano 3/16 (prima 8/16), inglese 11/16 secondo il controllo automatico, che è largo (conta giusto un fatto anche con dettagli sbagliati). Restano parole italiane storpiate e «Marenza» che riceve ancora risposte su Valdoria. Domande inglesi molto meglio delle italiane con la stessa adapter: coerente con l'ipotesi dell'utente (fatti tenuti in inglese), ma non provata.
- 30 novembre: il promemoria del 23 novembre è scattato; stato e ordine delle prove (chat 6 epoche, poi italiano, poi esperti a blocchi, poi controllo di qualità) riletti; nessun addestramento lanciato.

**Decisioni e punti aperti**

- Idea dell'utente: caricare in GPU una parte dei pesi per volta, addestrare tutti i pezzi su quella parte, salvare e unire. Valutata: i gradienti passano anche dai pesi congelati, quindi ogni parte richiederebbe comunque un passaggio completo del modello. La forma giusta è far scorrere i pesi strato per strato dentro ogni passo (il fork lo sa fare), con molti token per passo.
- Ordine: compilare il fork con CUDA, provarlo sul modello finto, poi sul modello vero con contesti 128, 512 e 1024 (dopo la prova su Basalt, che occupa la RAM).
- Precisazione dell'utente (23 novembre): caricare un blocco di strati alla volta, calcolare TUTTI i pezzi di testo su quel blocco e conservare i vettori di collegamento tra gli strati; stessa matematica dell'addestramento normale, ma ogni blocco si carica una volta sola per passaggio. Accettato: è l'addestramento con batch pieno, strato per strato. Resta che ogni aggiornamento della LoRA richiede un passaggio completo (i pesi cambiano), quindi il costo è passaggi × tempo di un passaggio.
- Due modi: (1) batch grande in un solo grafo (contesto lungo o più sequenze), senza codice nuovo se il trainer lo permette; (2) uno schedulatore strato per strato con le attivazioni conservate in RAM, che serve quando il materiale è troppo grande per la VRAM (corpus come la Cabala). Si misura prima (1).
- Per il metodo dell'utente servono tre cose nel fork: copie separate dei pesi per ogni passo del pianificatore, gradient checkpointing, e gli esperti a blocchi in GPU. Lavoro di ggml; da specificare se le misure lo giustificano.
- Sospeso dall'utente il 23 novembre: si riprende la settimana prossima (dal 30 novembre). Stato, scoperte e ordine delle prove sono nel diario del 23 novembre.

**Problemi futuri previsti e come pensiamo di risolverli**

- Il backward su GPU del modello vero non è provato; alcuni passi potrebbero ricadere sulla CPU.
- Il modello è 87 GB e la GPU ha 32 GB: la velocità dipende dal trasferimento dei pesi.
- Il modello finto è troppo piccolo per misurare la velocità (la GPU ci mette di più della CPU per l'avvio). Il tempo vero si misura sul modello vero, che aspetta la fine della conversione per la prova su Basalt (RAM).
- Prima misura sul modello vero (contesto 128, pesi in RAM, calcolo su CUDA): si ferma subito con «out of memory»: il fork prova a riservare 72 GiB di buffer di calcolo sulla GPU (probabilmente le matrici degli esperti dequantizzate per il passo all'indietro). Da risolvere prima di avere un tempo: meno moduli addestrati, parte degli strati su GPU, o un buffer per strato.
- La RTX 5090 ha circa 2,7 GB occupati: prima di addestrare va controllato cosa c'è caricato.

### 52. Skill nei piani: per passo o per tutto il piano (in attesa)

25 novembre. Skill nei piani: per passo o per tutto il piano. Controllato il 30 novembre: è già in master (commit 0055a8c73), i 4 test passano; non è stato provato su un piano vero né sulla pagina nel browser. IMPORTANTE.

**Fatto e problemi risolti**

- Costruito (25 novembre): campo skills sul passo azione e sul profilo del piano, risoluzione in tadamoo/planner/skills.py, consegna in plan_step_start (quelle del piano una sola volta per conversazione), selettore nella pagina Piani, test in tests/test_planner_skills.py. Non provato ancora su un piano vero con il modello e sulla pagina nel browser.
- Verificato il 30 novembre: nel ramo master, nessuna unione da fare.
- 2 dicembre: dopo una compattazione del contesto le skill del piano si ridanno al passo successivo (test passati). Manca la prova con un piano vero e Qwen.

**Decisioni e punti aperti**

- Oggi i passi per l'agente di un piano girano in una conversazione normale condivisa (la sessione tecnica legge solo le attese): le skill di un passo restano nella cronologia dopo il passo, e lo limita solo il testo («solo per questo passo»). Se un passo avrà una conversazione sua, riceverà le stesse liste all'avvio.
- Le skill del piano si danno una volta per conversazione: dopo una compattazione del contesto possono sparire (da decidere se ridarle).

**Problemi futuri previsti e come pensiamo di risolverli**

- Plausibile, non provato: una skill lunga data a ogni passo pesa sul contesto; per questo quelle di un solo passo vanno sul passo.
- Le istruzioni di una skill di un passo restano nella cronologia dopo il passo: i passi girano in una conversazione condivisa.
- Manca: prova con un piano vero e il modello vero; ridare le skill del piano dopo una compattazione (ora si danno una volta per conversazione).

### 55. Loop sui layer di Flash-Next e/o LoRA per output e ragionamento più lunghi (idea, da decidere) (in attesa)

Idea dell'utente (25 novembre, dalla risposta di Gemini): ripetere un blocco di layer (loop transformers), con o senza LoRA sul punto di rientro, e un modo di allungare l'output e il ragionamento. Valutazione data, niente costruito.

**Fatto e problemi risolti**

- Valutata la risposta di Gemini: le idee di base (ripetere un blocco, smorzare il residuo, uno stato per iterazione) sono sensate in principio; i guadagni dei loop transformers in letteratura vengono da modelli addestrati con ricorrenza (non verificato qui); ortogonalizzazione e scalatura SVD per «indurre un loop» sono speculative per questo modello.
- Strategia di tappa 0 ricevuta da basalt-69 (25 novembre, solo lettura del codice di master, niente compilato): modello «srotolato» a slot con mappa slot→layer sorgente, stato per iterazione, smorzamento scalando block_out, due prove d'identità gratuite, esperimento a eliminazione. Dettaglio nel diario.
- Tappa 0 costruita nel codice (25 novembre, compilato, test CPU verdi, nessuna prova su GPU): C0 base del banco scritta dal nostro motore (`--ppl-write-base`, `ppl_gate.py --write-base`), C1 mappa slot→layer sorgente, C2 lato file (196 punti classificati, riga per riga letta da basalt-69), C3 fattore `wscale` nei kernel di scrittura (nuovo `wscale_parity`), C4 flag `--layer-loop A:B:K` e `--layer-loop-alpha` con rifiuti, alfa per slot, identità delle conversazioni, C5 documenti. Con il loop acceso: scambi adattivi e look-ahead del prefill spenti.
- Prove sulla GPU (25-26 novembre): parità dei kernel verde; identità dei token contro il motore prima di C1 in tre percorsi e otto configurazioni (loop spento, K=1, alfa 1,0 e 0,1 su due finestre, K=3); piano di memoria lineare; base del banco scritta dal nostro motore (20 chunk di wikitext-2), banco deterministico. Setaccio e passo 3: nessuna finestra promossa; migliore [8,16) K=2 con eccesso +0,001 ± 0,011 ma top-1 89,6%; [8,12) +0,014, [12,16) +0,010 indecise; dopo il layer 16 il danno è grande; K=3 su [8,16) +0,063.
- Tappa 0 costruita e misurata sulla GPU: nessuna finestra promossa; la migliore [8,16) con K=2 (+0,001, top-1 89,6%); le 70 prove sono da decidere con te.

**Decisioni e punti aperti**

- Il limite di ~4.000 token di risposta non è un problema di profondità: prima end_turn_bias e una rampa dell'EOS (nodo 32), senza addestramento.
- 30 novembre: si fa in seguito.

**Problemi futuri previsti e come pensiamo di risolverli**

- Flash-Next ha 36 layer GDN con stato ricorrente (aggiornato una volta per token) e 12 di attenzione: un layer GDN ripetuto aggiorna lo stato due volte per lo stesso token, serve uno stato per (layer, iterazione). Il costo cresce con la frazione ripetuta, esperti compresi (un terzo della profondità ripetuto due volte: circa +33%).
- Proposta a tappe: (0) opzione del motore che ripete una finestra di layer k volte con smorzamento, misurata con PPL/KLD e le 70 prove (serve la GPU e il tuo via); (1) allungare l'output con un orientamento in inferenza; (2) la LoRA solo se la tappa 0 promette, dopo la ripresa dell'addestramento LoRA su GPU (settimana del 30 novembre).
- Decisione dell'utente: spendere le 70 prove (3-4 ore ciascuna) su [8,16) K=2, oppure chiudere la tappa 0. Su wikitext nessun beneficio misurato: se c'è, lo mostrano solo le 70 prove.

### 91. Prova generale del telegiornale (30 novembre): esito e cosa blocca (in attesa)

L'harness è arrivato alla fase video e si è fermato: il video montato non esiste. Deliverables: copione, 7 voci (75,8 s), piano di 11 riprese (la più lunga 9,71 s), indagine, pagina di revisione.

**Fatto e problemi risolti**

- Consegnato in `D:\tmp\scena_magyar\notizia_1\uscita`: `script.json`, voci, `plan.json`, `investigation.json`, `script_review.html`, `resoconto_prova_generale.md`.
- Cause delle attese e dei guasti trovate e corrette: tempo morto di 2 h 49 per una domanda senza risposta, 7 riscritture manuali delle voci, `editor_model` non passato.

**Decisioni e punti aperti**

- 30 novembre: in seguito.

**Problemi futuri previsti e come pensiamo di risolverli**

- Non è stato ancora detto a LTX Studio (`ltxstudio-ab`) l'esito finale e i percorsi; `tempi_tadamoo.json` non è definitivo.
- Il B-roll generato aspetta il profilo «Archive» di LTX; la prova generale non va rilanciata senza il tuo via.

### 96. Promemoria che aspettano te (in attesa)

Prova del LoRA su GPU (da riprendere, aspetta il tuo via), test del progetto Raspberry (`/wake`, `/sleep`, `/off`, BIOS Wake on LAN: sono tuoi), server di revisione sulla 8765 ancora acceso, canale YouTube «Magyar Hírek» (aspetta Chrome), comunicare il profilo «Archive» a LTX.

**Decisioni e punti aperti**

- 30 novembre: in seguito.

**Problemi futuri previsti e come pensiamo di risolverli**

- Nessuno di questi parte senza una tua parola.

### 114. «Hey Shan»: una frase che avvia da sola la chat vocale o l'avatar (in attesa)

2 dicembre, su tua richiesta: come «Hey Google», il sistema sente la frase e avvia una delle quattro forme delle scorciatoie Ctrl+Maiusc+F1/F2/F4/F5 (diretto o agente, solo voce o con l'avatar). Si imposta in Impostazioni > Voce/Avatar > Comune: cosa avviare (o spento), la frase, l'addestramento. Ascolto a cascata per non tenere lo STT grande sempre acceso: soglia di rumore, poi rilevamento della voce (Silero, già installato), poi un modello piccolo che cerca solo la frase; lo STT parte dopo la frase. Niente costruito.

**Fatto e problemi risolti**

- Misurato il 2 dicembre sul Intel GNA 3.0 del i9-14900K (OpenVINO 2023.3, contatori RAPL di Windows, blocchi alternati con il riposo): sullo stesso lavoro (circa 40 milioni di moltiplicazioni-somme, quanto openWakeWord ogni 80 ms) la CPU spende 15,6 mJ per inferenza (0,5 ms, un core al 99%), il GNA 7,8 mJ (2,1 ms, il programma usa il 9% di un core mentre aspetta). In tempo reale (12,5 inferenze al secondo) sono 0,2 W contro 0,1 W, calcolati; la misura diretta non li distingue dal rumore del PC (oscillazioni di qualche watt). openWakeWord sulla CPU: 0,84 ms e 26 mJ per pezzo da 80 ms, circa 0,33 W ascoltando senza sosta.
- Fatto il 2 dicembre: pacchetto voice/callbridge/wakeword (caratteristiche calcolate come dal vivo, rete 1536-64-64-1 in numpy, addestramento con torch su CPU), voice/wake_service.py con le route /wake/*, impostazioni wake in voice.json e /api/voice/wake, modello openwakeword-features nel catalogo, scheda in Voce/Avatar > Comune; test lato server e lato voce passati; documentazione docs/voice/wake.md.

**Decisioni e punti aperti**

- Deciso da te il 2 dicembre: openWakeWord.
- Deciso da te: di base l'addestramento solo sulla voce del proprietario (sue registrazioni della frase); l'addestramento per uso generico (voci sintetiche) solo se scelto apposta.
- Deciso da te: filtro facoltativo «solo la mia voce» con il riconoscimento già fatto (tadamoo/speech/voiceid.py: timbro e tono), sicurezza bassa.
- Deciso da te: tutto si imposta accanto alla scelta di cosa avviare, in Voce/Avatar > Comune.
- Deciso da te: niente insieme di confronto da 17 GB (solo per l'addestramento, non commerciale); un insieme piccolo nostro da dati liberi, meno pretese sullo scarto, prove prima di decidere quante ore.
- Da decidere: CPU adesso per tutti; GNA solo come scelta in più per i portatili, dato che sul desktop il guadagno è circa 0,1 W mentre c'è voce.
- Deciso da te il 2 dicembre: CPU per tutti adesso; il GNA non si usa.
- Deciso da te il 2 dicembre: le caratteristiche audio si scaricano da sole (all'avvio del server se mancano e quando si salvano le impostazioni della frase), unica eccezione alla regola dei download a mano. Scaricate sul tuo PC il 2 dicembre.

**Problemi futuri previsti e come pensiamo di risolverli**

- Addestrato solo sulla tua voce il modello impara la frase detta da te, ma non esclude con certezza le altre voci: a chiudere è il filtro della voce.
- Con poche registrazioni sbaglia di più (frase persa quando sei lontano o raffreddato, qualche attivazione falsa) rispetto all'addestramento con migliaia di voci sintetiche.
- Il microfono resta aperto: Windows mostra il microfono in uso.
- Il modello di openWakeWord non entra nel GNA così com'è (convoluzioni con 1 canale e larghezze sotto 16, operazione Max): servirebbe rifarlo per il GNA. Il plugin GNA esiste solo in OpenVINO 2023.3 (tolto dalla 2024.0); la libreria GNA è open source LGPL 2.1 e archiviata, il gna.dll del pacchetto OpenVINO ha licenza Intel proprietaria.
- Non provato con la voce vera né con il microfono vero; senza un insieme di parlato esterno le attivazioni false si correggono con «Non l'ho detto» e un nuovo addestramento.

### 118. Copilota per i colloqui: filo della chiamata, contesto, prova dal vivo su Teams (in attesa)

3 dicembre, su tua richiesta dopo il confronto con ParakeetAI: il copilota deve ricordare le domande e le tue risposte precedenti e sapere ruolo e azienda; poi una prova vera su Teams con un intervistatore che parla, ti contesta gli errori, e il copilota aperto; verifica che la finestra sparisca dalle condivisioni con il metodo più aggiornato.

**Fatto e problemi risolti**

- 3 dicembre: filo della chiamata (domande, tue risposte dal microfono, risposte dette dal copilota) e «Copilota: su questa chiamata» in ogni suggerimento; GET /copilot/thread; esclusione dalla cattura riletta e rifiutata prima di Windows 10 2004; provata sul tuo schermo (99% visibile senza, 0% con). Script della prova dal vivo e pagina di revisione pronti (tests/live/copilot_interview.py).

**Problemi futuri previsti e come pensiamo di risolverli**

- La prova vera serve il server acceso con STT e TTS, mentre LTX usa la GPU; Playwright per Python non è nella .venv.

### 152. Fornitori: nessun modello cambia da solo, la chat ti fa scegliere, e la pagina dice chi risponde davvero (in attesa)

Tue decisioni del 20 dicembre. Una chiamata va solo al modello a cui la funzione è puntata. Se non la prende, la chat ti dice quale modello non ha risposto e perché, e ti propone un bottone per ogni modello che può subentrare, più «Non ora», «No, non fare questo task» e «Lo cambio io a mano». La chat scrive chi risponde quando non è il modello scelto, e la barra in alto dice di chi è l'ultima risposta.

**Fatto e problemi risolti**

- Controllate le chiavi: i tre fornitori su Qwen Cloud rispondono a una chiamata vera (deepseek-v4.1-flash-1214, qwen4-max-preview che risponde come qwen4-max, qwen3.8-flash).
- Trovato nel registro delle chiamate: in sette giorni 797 chiamate della sessione tecnica, 416 delle memorie e 38 dell'esecutore hanno avuto risposta da Z.AI glm-5.4 mentre ogni funzione era puntata sul motore locale; l'interruttore «sessione tecnica su fornitori esterni» era spento e il passaggio lo scavalcava.
- Fatto: la domanda in chat (tipo llm_handover: chi non ha risposto e perché, chi prenderebbe la chiamata; «sì, per questa conversazione» o «no»). Il sì vale per la conversazione e per i suoi lavori di contorno; il no lascia l'errore del fornitore scelto. Dove nessuno può rispondere (lavori del server, esecuzioni non seguite) la chiamata resta dov'era puntata.
- Fatto: i lavori rapidi della sessione tecnica escono dal PC solo con il loro interruttore acceso, anche se la conversazione ha avuto il sì.
- Fatto: nota nella conversazione («risponde X al posto di Y: motivo», «risponde di nuovo Y»), prima delle parole della risposta; barra in alto «l'ultima risposta è di X» quando non è il fornitore scelto (letto dal registro delle chiamate). Anche nell'app del telefono (da ricompilare).
- Provato sull'app di prova con un fornitore finto che non risponde e Qwen 3.8 Flash dopo di lui: domanda nella chat e nella finestra, sì e no, nota, barra in alto; dopo il no nessun fornitore è stato chiamato. Test: giro largo sul codice finale (362 file) 6.481 verdi e 17 rossi, nessuno nei file toccati: tempo del corpo (3), origine e porta (2), profondità della grammatica (5), prove a vuoto all'avvio, pagina voce, altezza delle schede (chatdisplay.css), testo del rapporto eval_alternate, modulo di pagamento nel browser, e due che da soli passano (test_knowledge_settings, test_subagent). App del telefono: 406 verdi e 2 rossi in personal_engine_test.dart, in una parte non toccata.
- 20/12 mattina (tua decisione «non voglio il cambio automatico del modello»): tolto ogni passaggio automatico, anche verso il motore locale e il Modello principale, anche per i giudici. La domanda ora ha un bottone per ogni modello nell'ordine dell'elenco, più «Non ora» (richiede dopo dieci minuti), «No, non cambiarlo: non fare questo task» e «Lo cambio io a mano» (chiudono la richiesta). Tolti dalla pagina Modelli l'avviso e la riga del ripiego. Visto sull'app di prova in italiano con Qwen 3.8 Flash; nella prova trovato e corretto un difetto dei bottoni nella finestra «Qualcosa aspetta te». Test delle parti toccate: 395 verdi.
- 20/12 mattina, bottoni (tua richiesta): le domande dell'harness (quale modello, strumento mancante) non aprono più la finestra «Qualcosa aspetta te»; si risponde nella chat con bottoni piccoli. Restano nella scheda Azioni richieste. Visto sull'app di prova.

**Decisioni e punti aperti**

- Deciso: nessun «sì permanente»: senza qualcuno che risponda, la chiamata fallisce.
- Da decidere: togliere la finestra «Qualcosa aspetta te» anche per le altre domande (permessi, pagamenti), che oggi la usano ancora.

**Problemi futuri previsti e come pensiamo di risolverli**

- Con il motore locale spento o occupato, i lavori che non possono chiedere (memorie, pianificatore, esecuzioni non seguite, controlli tecnici) non vengono fatti.
- La frase d'errore dopo «No» e «Lo cambio io a mano» è in inglese.
- Non provato: l'app del telefono (da ricompilare), «Non ora» e «Lo cambio io a mano» sull'app (provati solo dai test), il caso «nessun modello caricato» sul server vero.

### 153. «Work until done»: revisione completa, obiettivo fissato all'inizio, e gli altri controlli di fine turno (in attesa)

Tua richiesta del 20 dicembre. Com'era non verificava il risultato e faceva rifare (143 richiami dal 5 novembre, 1.495 chiamate dopo). Ora: obiettivo scritto all'inizio, un solo controllo finale che legge le chiamate fatte come prova, un solo rimando, e ciò che manca ancora viene scritto a te sotto la risposta. Il confronto con le parole della richiesta è dentro lo stesso controllo. Pagina: docs/plans/work_until_done_review.md.

**Fatto e problemi risolti**

- Misurato sui registri: 143 richiami in 15 cartelle (120 dal lettore, 23 dalla regola sulle parole), 50 al secondo giro; dopo la nota altre chiamate in 109 casi, più di 20 in 19 casi.
- Difetti trovati: risposta tagliata a 2.500 caratteri e poi giudicata troncata; nessuna prova del lavoro, solo un conteggio (dell'intera conversazione, non della richiesta); la regola «hai detto che non sei riuscito» rimandava al lavoro anche un «non si può» onesto; una domanda di conferma alla persona contava come lavoro non finito; veniva giudicato il modo e non il risultato; la nota chiedeva sempre di fare.
- Fatto: il lettore riceve richiesta, chiamate della richiesta, conteggio e risposta (interi, o inizio e fine con la riga «tolto dal controllo»); regole nuove; la regola sulle parole è tolta; la nota dice «non rifare ciò che è fatto: se c'è, di' dov'è; se manca, fai solo quella parte».
- Confronto su dodici casi scritti a mano con Qwen 3.8 Flash: 8 verdetti giusti su 12 prima, 12 su 12 dopo (confronto di sviluppo, non una prova).
- 20/12 notte: obiettivo fissato all'inizio (tua decisione): fino a sei esiti verificabili scritti dalla sessione tecnica quando la richiesta comincia, tenuti nella scheda della missione e riletti alla fine; visto sull'app di prova con Qwen 3.8 Flash (tre esiti, circa 290 token, controllo finale sì). Dodici casi a mano: 11 giusti su 12.
- 20/12 notte: altri controlli di fine turno rivisti. Gate e hook di stop: mai scattati, nulla da cambiare. Elenco dei compiti: la nota non dice più «finiscili» e il rimando viene registrato. Confronto con le parole (review, 27 rimandi su 100 letture): non giudica più il risultato, lascia passare chi ha già detto cosa non ha fatto, chi chiede e chi corregge un nome scritto male; la nota non dice più «rifai». Dieci casi a mano: 6 o 7 giusti prima, 9 dopo.
- 20/12 mattina (tue risposte): un solo rimando, poi una riga a te («Controllo finale: questo potrebbe mancare ancora…»); un solo controllo finale al posto di due (tolti tadamoo/review.py e il suo interruttore). Il lettore risponde in due righe: 21 verdetti giusti su 22 casi a mano con Qwen 3.8 Flash.
- 20/12 pomeriggio: nella prova di efficienza, dodici richieste vere: nessun rimando. Trovato e corretto sull'app: una richiesta che lasci in attesa dello strumento nuovo veniva rimandata al lavoro dal controllo; ora non viene controllata.

**Decisioni e punti aperti**

- Il confronto con la scheda (prompt analysis) è spento e non è stato rivisto.
- Da decidere: saltare il controllo finale quando l'obiettivo scritto all'inizio è vuoto (un saluto, un grazie).

**Problemi futuri previsti e come pensiamo di risolverli**

- Una risposta che rinuncia troppo presto non viene più spinta a cercare un'altra strada.
- Tutte le misure sono con Qwen 3.8 Flash e con casi scritti a mano: non provato con il lettore dell'uso reale (la sessione tecnica del modello locale).
- Un «non fare» già violato compare nell'obiettivo e il lettore lo segnala all'agente: porta a un'ammissione, non a lavoro in più.

### 154. Efficienza dell'harness: prova su una serie di richieste (in attesa)

Tua richiesta del 20 dicembre. Dodici richieste vere su un server di prova (Qwen 3.8 Flash): nessun rimando, nessun nuovo tentativo, nessun ciclo; il modello prende l'80% del tempo, l'harness il 16%, in due punti. Il costo fisso più grande sono i 155 strumenti mandati a ogni chiamata (circa 39.000 token). Pagina: docs/plans/harness_efficiency_review.md.

**Fatto e problemi risolti**

- Misurato: 375 secondi in tutto; modello 300, strumenti 14, harness 60. Script ripetibile in tests/live/harness_efficiency.py.
- Tempo dell'harness: da 5,5 a 7,5 secondi al primo messaggio di una conversazione (avvio del processo e una chiamata che dà un nome all'argomento, in fila) e circa 1 secondo alla fine di ogni richiesta (controllo finale).
- Catturato ciò che una conversazione manda al modello: circa 155.000 caratteri a chiamata, l'88% sono le descrizioni di 155 strumenti; piani, conoscenza, computer, browser e compiti sono 66 strumenti e il 43% di quel testo.
- Trovato e corretto: il controllo finale rimandava al lavoro una richiesta lasciata in attesa dello strumento nuovo.
- 20/12 sera: la finestra «Permanente / Volatile» a ogni conversazione nuova resta com'è (tua decisione).
- 20/12 notte (tue decisioni): il nome dell'argomento viene dato accanto al lavoro e la prima richiesta non aspetta più; nessun controllo finale su un messaggio che non chiede niente.
- 20/12 notte: verificato su un server di prova che ogni conversazione della Chat ha la sua cartella e che cancellarla, o chiudere la finestra di una momentanea, toglie anche la cartella.

**Problemi futuri previsti e come pensiamo di risolverli**

- Una serie sola, con un modello cloud: i secondi della sessione tecnica non sono quelli del modello locale.
- Il percorso dei testi lunghi a parti non è stato esercitato: con il cloud il testo lungo esce in una chiamata sola.

### 155. Come gli strumenti vengono mostrati al modello: pochi interi, gli altri in elenco e a richiesta (in attesa)

Tua richiesta del 20 dicembre, modo A scelto da te. Fatto: restano definiti i 25 strumenti più usati (contati sul tuo uso), gli altri sono un elenco nel prompt e il modello li usa dopo aver chiesto la definizione. Misurato con il modello locale: 11 risposte giuste su 11 come prima, nessun peggioramento. Acceso in partenza dal prossimo riavvio; si spegne dalle impostazioni della chat. Dalla tabella delle funzioni senza strumento hai scelto contatti, lezioni, Telegram, esportazione, connettori e routine: costruiti il 20 sera.

**Fatto e problemi risolti**

- Misurato sull'uso vero di 45 giorni (16.514 chiamate): i 15 strumenti più usati fanno l'86% delle chiamate, i 25 il 93%, i 40 il 97%; 65 dei 155 offerti non sono mai stati chiamati.
- Misurato il risparmio tenendo interi i 25 più usati: con il modo «freddo» di oggi −35%, con un elenco di una riga per strumento −67%.
- Primo giro della revisione: i 35 strumenti registrati e non dati alla conversazione catturata stanno tutti dietro un'impostazione; 46 gruppi di funzioni del server su 88 non hanno uno strumento.
- 20/12 notte: costruito il modo A (tadamoo/tool_list.py): conteggio d'uso vivo, insieme di partenza, elenco nel prompt, use_tool letto come chiamata dello strumento vero. Visto su un server di prova con Qwen 3.8 Flash: 29 strumenti definiti e 127 in elenco, due strumenti dell'elenco usati dopo tool_help.
- 21/12: committato; visto sull'app di prova (casella nelle impostazioni della chat, conversazione nuova a 15.400 token invece di circa 39.000). Tabella «ogni funzione ha il suo strumento?» scritta: docs/plans/tool_coverage_table.md.
- 21/12: misura con il modello locale (Qwen4-35B-A3B-heretic22, 600 W), undici richieste per parte su dati puliti: 11 giuste su 11 in entrambi i modi, 49,7 s contro 63,5, i tre strumenti rari trovati. Opzione accesa in partenza per le conversazioni del server.
- 20/12 sera: costruiti gli strumenti scelti da te dalla tabella: contatti (aggiungi, cambia, elimina, cerca), lezioni (leggi, aggiungi), messaggio alla tua chat Telegram, esportazione della conversazione, esecuzioni delle routine, gestione dei connettori. Non fatti per tua scelta: consumi e stato della macchina.

**Decisioni e punti aperti**

- Da decidere, riga per riga della tabella: quali funzioni senza strumento il modello deve poter usare (contatti, consumi, lezioni, Telegram, esportazione, stato della macchina, connettori, routine).

**Problemi futuri previsti e come pensiamo di risolverli**

- Un modello che non vede la definizione può non pensare allo strumento: va misurato con il modello locale prima di cambiare il predefinito.

### 159. Nuovo sistema di attenzione ai movimenti (traffico della telecamera dall'hotspot del PC) (in attesa)

Per il viaggio resta il rilevamento fatto dal PC sul flusso (circa 0,2% del PC), con invio dei filmati al server. Al ritorno: osservare il traffico della telecamera passandolo dall'hotspot del PC per capire da che porta parte l'avviso verso il cloud. Scartati: eventi ONVIF (sempre «acceso»), registro SDK dell'app (offuscato). Il router è un Sagemcom/TIM: poco accesso.

### 162. Smart Home: scelte tue per attivare tutto (decisione aperta)

Giorni di conservazione dei filmati sul server; il tuo numero per la chiamata a te; l'indirizzo in ungherese da approvare; se rimettere una password sul flusso; se far partire la sorveglianza da sola con l'applicazione. Le chiamate vere si provano con un numero di prova, mai con il 112.

### 163. Sorveglianza come componente a sé, registrato nella GUI, con riserva, sul server di Tadamoo (in attesa)

Al ritorno: il programma di sorveglianza diventa un componente registrato nella GUI, con uno o più di riserva se non funziona, e alla fine gira sullo stesso server dove gira Tadamoo. Per ora resta sul PC (deciso da te il 22 dicembre), con avvio automatico all'accesso.

### 165. Orologio Galaxy Watch: la voce passa dal telefono (in attesa)

Fatta l'app dell'orologio (mobile/wear) e il collegamento sul telefono (Impostazioni > Collegamento orologio): l'orologio è microfono e altoparlante, il telefono porta solo la voce al PC e la risposta all'orologio, senza riconoscerla né leggerla. Provato: i test dei messaggi e del relay (16), il lato Flutter (6) e il gateway del PC con un finto orologio (3); le due app si compilano e sono firmate con la stessa chiave. Non provato su un orologio vero: la banda del collegamento Bluetooth, il microfono e l'altoparlante dell'orologio, il servizio acceso a schermo spento.

### 166. Orologio: quali altre funzioni aggiungere (decisione aperta)

Proposte, dalla più semplice: tocco dal quadrante (Tile) e tasto Home; le domande dell'agente con Sì e No sull'orologio; controlli rapidi (personalità, diretto o agente, ferma); dettare al PC; accendere il PC con il Raspberry; vivavoce continuo con le cuffie; battito e passi all'agente (a tua scelta). Scegli quali.

### 174. KDP: «The Brotherhood of the Orphans: Harvest of the Gods» (decisione aperta)

Inviato in revisione la sera del 28 dicembre a 4,99 $ con il file fatto dal .md. Decisioni tue del 29: prezzo 9,99 $, il tuo docx con cuneiformi e geroglifici, descrizione nuova (versione D5), dichiarazione IA del testo «Entire work, with extensive editing».

**Decisioni e punti aperti**

- Pianificazione 1094e6 alle 9:00 del 29 dicembre: se il libro è Live applica le modifiche e lancia la promozione gratuita; se è ancora in revisione riprova dopo 3 ore.
- Resta da decidere la dichiarazione IA della copertina (minimal o extensive editing).
