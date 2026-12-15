# Capacità apprese: rischi e alternative scartate

Parte del piano in [index.md](index.md). Le contromisure marcate «proposta» non sono requisiti del
proprietario: si costruiscono solo con il suo sì.

## Rischi

### R1. La ricerca fa partire la ricetta per una richiesta che non era quella

È il rischio più probabile. Decidere con solo codice che una frase in lingua naturale è «la stessa
richiesta» è fragile: negazioni («non chiamare»), condizioni («se non risponde entro le sei»), due valori
dello stesso tipo, una frase che ne cita un'altra. Con uno strumento in `NEVER_ASK` nessuna domanda ferma
l'errore: la telefonata parte.

Contromisure nel piano: la richiesta deve essere coperta **per intero** dal modello di frase e dai valori
dei parametri, una parola in più toglie l'esecuzione diretta; un solo candidato; parametri estratti senza
ambiguità; casi `match` negativi generati per ogni capacità; una correzione della persona toglie
l'esecuzione diretta a quel modello di frase.

Proposte: l'esecuzione diretta arriva in una fase successiva all'offerta al modello e ha un interruttore
suo; conferma alla prima esecuzione diretta di ogni versione, con i parametri riconosciuti in vista.

Ciò che resta: una frase che il codice vede identica e la persona intende diversa («chiama il 333…» detto
dettando un appunto). Nessun controllo sulla forma lo vede.

### R2. Erosione silenziosa dei permessi

È il rischio più grave se capita, perché non si vede: un'azione parte senza la domanda che una chiamata in
diretta avrebbe fatto.

Chiuso per costruzione, non per controllo: la ricetta è dichiarativa e l'interprete ha una sola via verso
gli strumenti, `AgentLoop.call_tool`, con il `PermissionManager` della conversazione. I canali da non
aprire, ognuno con il suo test:

- una classe di effetto o una regola `allow` per la capacità invece che per lo strumento;
- `UNASKED` impostato dall'interprete;
- l'esecuzione diretta fatta partire da testo arrivato da fuori (toglierebbe senso a «ordine diretto» di
  `NEVER_ASK`);
- `run_learned` registrato con una classe che fa passare o chiedere al posto dei passi;
- un interprete che riceve il registro degli strumenti;
- una ricetta che contiene Python (vedi A2).

Il test di equivalenza è scritto prima dell'interprete e resta nel giro dei test di CPU.

### R3. Generalizzazione sbagliata da poche tracce

Tre tracce dello stesso giorno con lo stesso numero non dicono cosa è variabile. Un valore creduto fisso
rende la capacità inutile; un valore creduto parametro, quando era fisso per un motivo, la rende sbagliata.

Contromisure: un valore conta come parametro solo se viene dalle parole della persona o da un risultato
precedente; un valore non spiegato tiene la bozza in bozza; senza variazione tra le tracce la capacità
nasce specifica e copre solo quella richiesta; la ricetta deve riprodurre esattamente ogni traccia; la
persona vede l'origine di ogni passo.

Ciò che resta: tre successi nelle stesse condizioni non provano che la ricetta regga in condizioni diverse
(un altro giorno della settimana, un numero estero). Si scopre al primo fallimento.

### R4. Lo strumento cambia e la ricetta no

Coperto per ciò che il registro sa: firma di schema, effetto e `outward`, stato `stale`, test rieseguiti.
Non coperto: uno strumento che cambia comportamento a parità di schema, e un servizio esterno che cambia.
Quelli si vedono solo eseguendo, e passano dal percorso dei fallimenti.

### R5. Azione irreversibile fatta due volte dopo un fallimento a metà

La ricetta fa il passo 1 (irreversibile), fallisce al 2, il modello riparte e rifà il passo 1.
Contromisura: la nota al modello elenca i passi già eseguiti con i risultati e chiede di controllarli prima
di ripeterli. Resta affidato al modello: è lo stesso limite di `INTERRUPTED_NOTE`.

### R6. Una prova del successo che non prova

Un identificativo restituito non garantisce che l'azione abbia avuto l'effetto voluto (la chiamata è
«conclusa» ma ha risposto una segreteria). Contromisure: la tabella è per strumento e prudente; il codice
di uscita da solo non basta; la correzione della persona al messaggio dopo cancella la traccia; a ogni
esecuzione il modello della conversazione legge il risultato e può bocciarlo, e la persona ha Giusto e
Sbagliato ([revisione-e-giudizio.md](revisione-e-giudizio.md)). Ciò che resta: un successo tecnico che né
il modello né la persona notano insegna. E la revisione arriva ad azione fatta: non ferma niente.

### R7. Dati personali nelle tracce

Una traccia contiene argomenti interi: numeri, nomi, testi. Contromisure: tutto nella cartella dati
dell'utente e mai in quella del progetto; segreti mascherati, e una traccia con un segreto in un passo
utile non insegna; scadenza delle tracce che non diventano capacità; «Cancella tutte le tracce»;
interruttore spento significa nessuna cattura. Nelle esportazioni (`.pskill`) vanno solo ricetta e
parametri, non le tracce.

### R8. Istruzioni iniettate che diventano una capacità

Una pagina letta dal modello può avergli fatto fare un'azione; se riesce, quella sequenza diventerebbe una
ricetta eseguita poi senza il modello. E i risultati degli strumenti arrivano al modello che generalizza.

Contromisure nel piano: il modello che generalizza sceglie passi delle tracce e non ne scrive; i risultati
gli arrivano recintati; ogni testo che torna passa `inject_screen`; il cancello delle istruzioni già
esistente (`note_instructions`) ferma in diretta le azioni dopo un testo che parla all'IA.

Proposta: una traccia in cui un passo utile che cambia qualcosa è avvenuto dopo l'ingresso di contenuto
esterno (`untrusted_since_user`) non insegna. Costo: non si imparano i compiti «leggi dal web, poi agisci».

### R9. Parametri dentro un comando di shell

Un valore della richiesta inserito in una riga di comando può cambiarne il senso. Il comando risolto passa
comunque dai permessi (regole `deny`, `allow` per istruzione, uscita verso l'esterno), ma al livello Auto
passa tutto. Proposta: in un passo `shell_command` un parametro è accettato solo se di tipo chiuso (numero,
data, telefono, scelta, percorso) ed è citato dall'interprete per la shell in uso; con testo libero la
capacità resta in bozza con il motivo scritto.

### R10. Costo

Una chiamata al modello per nascita e una per correzione, con un tetto ai tentativi, fuori dal turno, sulla
sessione tecnica. La ricerca è una interrogazione FTS5 in memoria per richiesta. I test non usano il
modello. Da misurare alla fase 1: quanti token costa una generalizzazione vera.

### R11. Troppe capacità, o doppie

Frasi diverse per la stessa azione creano gruppi diversi. Contromisure: una traccia con la stessa impronta
di passi e gli stessi tipi di parametri di una capacità esistente le aggiunge un modello di frase invece di
crearne un'altra; le bozze scadono; l'elenco ha filtro e ricerca.

### R12. Modifica a mano

Una ricetta modificata dalla persona può chiamare qualunque strumento: è una sua scelta, e ogni passo passa
comunque dai permessi. I test ricalcolati dicono cosa non è più coperto da una traccia; la capacità resta
`trial` finché un'esecuzione vera non lo conferma.

### R13. Il modello boccia a torto, o un testo esterno lo fa bocciare

Il turno di chiusura legge risultati che possono contenere testo arrivato da fuori, e un modello può
giudicare male. Effetto massimo: una capacità buona viene sospesa o corretta per niente, e il lavoro torna
al modello. Contromisure: una bocciatura conta come un fallimento e non corregge da sola; `learned_report`
può solo togliere fiducia; Giusto della persona annulla la bocciatura; ogni correzione passa le stesse
regole di accettazione e i test.

### R14. La scheda di convenienza sbaglia

Le soglie non sono misurate. Un `no` sbagliato non fa danni, toglie un risparmio: è nell'elenco con il
motivo e la persona può forzarlo. Un `direct` sbagliato porta al rischio R1. La misura del ragionamento è
fatta di indizi: un compito che richiede giudizio ma produce per caso tre tracce uguali passa, e si scopre
con le bocciature.

### R15. Un blocco corretto rompe le ricette che lo usano

Contromisura: versione fissata e adozione solo con i test della ricetta verdi ([blocchi.md](blocchi.md)).
Ciò che resta: la gestione delle dipendenze è codice in più, e può sbagliare.

## Alternative scartate

**A1. Mettere gli script dentro `lessons.md`.** Il formato riduce ogni campo a una riga di 500 caratteri
al massimo, elimina le voci meno confermate oltre il tetto, e una lezione è un consiglio letto dal modello. Uno
script eseguito senza il modello è un'altra cosa.

**A2. Generare abilità personali in Python.** Tutto il necessario esiste (`distill`, `runner`,
`_run_skill_task`), ma lo script gira come programma della persona, fuori dai controlli per tutto ciò che
non passa da `tool()`. Va bene per uno script che la persona scrive o accetta; non per uno scritto da un
modello ed eseguito in automatico. Non si può nemmeno sapere dal testo, con certezza, quali strumenti usa
(`check.tools_used` vede solo i nomi scritti per esteso). Resta come esportazione, per scelta della persona.

**A3. Imparare da un solo successo.** Una traccia non distingue i parametri dalle costanti né i tentativi
dai passi necessari.

**A4. Fiducia per capacità** («consenti sempre questo script»). È esattamente l'erosione del requisito 6:
una ricetta approvata chiamerebbe uno strumento che in diretta chiede.

**A5. Ricerca con un modello o con embedding.** Una chiamata in più a ogni richiesta, un risultato che non
si ripete uguale, e una soglia di somiglianza che decide se parte una telefonata. Il requisito 7 chiede
codice.

**A6. Uno strumento per ogni capacità.** La lista degli strumenti del modello cambierebbe a ogni capacità
nata o sospesa, e con lei il prefisso del prompt. `capabilities.py` ha già scelto il contrario: quattro
definizioni fisse qualunque sia il numero di voci.

**A7. Riprovare da soli la ricetta fallita**, uguale o con piccole variazioni. Ripete alla cieca azioni che
possono essere irreversibili e nasconde l'errore invece di portarlo a chi può capirlo.

**A8. Imparare anche dai fallimenti.** I fallimenti insegnano già, come consigli, in `lessons.py`
(`_error_fixes`, `_refusals_avoided`). Una ricetta nasce solo da ciò che è riuscito.

**A9. Ricavare le tracce dal registro di audit.** Tiene degli argomenti l'hash e un'anteprima tagliata:
serve a verificare, non a rifare.

**A10. Provare le capacità rieseguendo l'azione vera.** Un test che telefona o spedisce non è un test. Le
ricette si provano contro risultati registrati; la prova vera è la prova del successo durante l'uso.

**A11. Il giudizio del modello come segnale di successo.** «Fatto» scritto dal modello è proprio ciò che il
requisito 1 esclude.

**A12. La conferma di una ricetta corretta eseguendola.** Dopo una correzione la versione nuova si conferma
confrontandola con ciò che il modello fa in diretta alla richiesta successiva, non facendola girare.

**A13. La risposta scritta dall'harness, senza modello.** Il risultato arriverebbe alla persona senza che
nessuno lo abbia letto. Scelta del proprietario: passa sempre dal modello della conversazione.

**A14. Un punteggio di convenienza con pesi.** I pesi sarebbero numeri inventati, e un totale non dice alla
persona perché una cosa non è stata imparata. Domande in ordine, ognuna con il suo motivo.

**A15. Far decidere al modello cosa imparare.** Una chiamata per ogni candidato, e un giudizio che non si
ripete uguale. Il modello ha solo un campo, nella chiamata che già esiste, e può solo dire no.

**A16. La sessione tecnica per rivedere il risultato.** Costa meno, ma non conosce la conversazione e non
può proseguire il compito.

## Cosa non è stato misurato

Niente di questo piano è provato su conversazioni vere. In particolare non si sa: quante richieste reali
tornano con la stessa firma abbastanza da far nascere una capacità; quante tracce reali hanno una prova del
successo nella tabella iniziale; quanto spesso il codice da solo spiega tutti i valori; quanto è largo, in
pratica, il varco del rischio R1; quanti turni fa risparmiare una ricetta e quanto costa il turno di
chiusura; quanto spesso gli stessi pezzi ricorrono in compiti diversi. La fase 0 cattura senza eseguire
proprio per avere questi numeri prima di costruire il resto.
