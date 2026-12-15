# Capacità apprese: fiducia, esecuzione, errori

Parte del piano in [index.md](index.md).

## La regola

Una ricetta non ha mai più fiducia degli strumenti che chiama. In pratica: **una ricetta non è un soggetto
dei permessi**. Non ha una classe di effetto sua, non ha una regola `allow` sua, non ha un'approvazione
sua. È una sequenza di chiamate, e ogni chiamata è giudicata come se l'avesse fatta il modello in quel
momento, in quella conversazione.

## Una sola via verso gli strumenti

L'interprete (`run.py`) chiama ogni passo con `AgentLoop.call_tool(name, arguments, checkpointed)`, il
metodo che usano già le abilità personali (`personal_skills/hosting.py`). Quel metodo passa da
`AgentLoop._execute`, cioè nell'ordine: controllo del ruolo, validazione degli argomenti, segreti in una
chiamata verso l'esterno (`ask_leak`), hook della persona, mod, `PermissionManager.evaluate` con il nome
vero dello strumento, la sua classe di effetto, gli argomenti risolti e `outward`, checkpoint, esecuzione,
audit. La chiamata è mostrata e tenuta nella conversazione come quelle del modello.

L'interprete non riceve il registro degli strumenti: non ha modo di eseguirne uno senza passare di lì.

Il `PermissionManager` è quello della conversazione, quindi lo stato è lo stesso di una chiamata in
diretta: livello, modo piano, regole `deny` e `allow`, `always_ask`, Regola del Due con ciò che la
conversazione ha già letto, istruzioni trovate in testi esterni in attesa di autorizzazione, approvazioni
già date per quella chiamata esatta (`fingerprint`), il modello che approva al posto della persona
(`approver`), se configurato.

Ogni evento `tool_start` e `tool_end` di un passo porta `learned: "<id>@<versione>"`, come le chiamate di
`run_script` portano `script`; la stessa nota va nel registro di audit.

### Lo strumento `run_learned`

È registrato come `PURE` e non `outward`: non fa niente da sé, quindi non aggiunge né una domanda né un
lasciapassare. In modo piano passa, e ogni passo che cambia qualcosa viene rifiutato dal modo piano come
sempre. Se fosse registrato come irreversibile la persona riceverebbe due domande per la stessa azione.

### Cosa non esiste, apposta

- Nessuna regola `allow` per `learned:*` e nessun pulsante «consenti sempre questa capacità». Le regole
  restano per strumento, come oggi.
- L'interprete non imposta mai `UNASKED` (il contesto che risponde sì a ogni domanda, usato dalle app MCP).
- Un passo rifiutato (regola `deny`, la persona dice no, modo piano) ferma la ricetta. È una decisione
  della persona, non un fallimento della ricetta: non conta per la sospensione e il modello è informato del
  rifiuto come per una sua chiamata.

### `phone_call` e `NEVER_ASK`

Oggi `phone_call` è in `NEVER_ASK` (`tadamoo/permissions.py`): a nessun livello fa una domanda solo perché
è irreversibile, finché la conversazione non ha letto contenuti esterni («a direct order never asks; after
outside content was read it is not one»). Restano le regole `deny`, il cancello delle istruzioni e la
Regola del Due.

Una ricetta che chiama `phone_call` passa per la stessa riga di codice, quindi si comporta allo stesso
modo. Perché l'equivalenza regga serve che l'esecuzione diretta parta solo da un ordine diretto: per questo
la ricerca si fa solo sulle richieste della persona e sugli ordini di `provenance.ORDERS`, mai su testo
arrivato da fuori ([generalizzazione-e-ricerca.md](generalizzazione-e-ricerca.md)).

Conseguenza da avere chiara: con una telefonata l'unico filtro tra una frase della persona e una chiamata
vera è la ricerca. È il rischio R1 in [rischi.md](rischi.md).

### Il test di equivalenza

Scritto prima dell'interprete. Per una griglia di condizioni (tre livelli, modo piano, regole `deny` e
`allow`, `always_ask`, contenuto esterno letto o no, dati privati o no, presidiata o no, uno strumento in
`NEVER_ASK`, uno in `EXCEPTION_TOOLS`) e alcune ricette d'esempio: la sequenza di decisioni e di domande
prodotta eseguendo la ricetta deve essere uguale a quella prodotta facendo le stesse chiamate come chiamate
del modello. Una differenza qualunque fa fallire il test.

## Sessioni non presidiate

Come stanno le cose oggi, in diretta:

- In una sessione `unattended` una domanda non blocca: è approvata subito, salvo le eccezioni con nome
  (`question_source`), che vengono parcheggiate per la persona. `EXCEPTION_TOOLS` mette `phone_call` e
  `meeting_join` tra le eccezioni (`people`).
- Il parcheggio scatta solo **se una domanda viene fatta**. `phone_call` è in `NEVER_ASK`, e al livello
  Auto non si chiede niente: in tutti e due i casi `_decide` risponde sì prima di arrivare a una domanda.
  Quindi oggi una telefonata in una sessione non presidiata aspetta la persona solo se la conversazione ha
  letto contenuti esterni e il livello non è Auto, o se un hook o il cancello delle istruzioni lo chiedono.
- Il commento in `tadamoo/permissions.py` accanto a `NEVER_ASK` dice che con nessuno presente la telefonata
  aspetta comunque: non descrive il codice.

Comportamenti possibili per le ricette, a scelta del proprietario:

| | Comportamento | Effetto |
|---|---|---|
| A | uguale alla chiamata in diretta | la ricetta gira; ogni passo passa dagli stessi controlli. Per `phone_call` oggi: nessuna attesa, come in diretta |
| B | in una sessione non presidiata mai l'esecuzione diretta, solo l'offerta al modello | la decisione di chiamare resta al modello; i controlli sono gli stessi di A |
| C | le capacità apprese non si usano nelle sessioni non presidiate | il modello fa tutto come oggi |

Proposta: A. B e C tolgono la ricetta ma non la telefonata: in una sessione non presidiata il modello può
già chiamare senza che nessuno venga atteso. Se la telefonata non presidiata deve aspettare la persona, il
punto da cambiare è il percorso in diretta, e la ricetta lo erediterebbe da sola. È una decisione separata
da questo piano.

In ogni caso, nelle sessioni non presidiate:

- le tracce si catturano come altrove (la prova del successo non dipende da chi guarda);
- non c'è la conferma della prima esecuzione (nessuno può darla): con l'opzione «la prima volta», la prima
  esecuzione di una versione avviene solo in una sessione presidiata;
- una ricetta che fallisce passa la richiesta al modello, come altrove.

## Fallimenti

### Un fallimento

La ricetta si ferma al passo fallito: errore dello strumento, `expect` non soddisfatto, parametro non
valido. Non viene rieseguita, né quel passo né la ricetta. Una riga va in `runs.jsonl` con il testo esatto
dell'errore.

La richiesta passa al modello della conversazione, con una nota dell'harness: quale capacità è stata
provata, a quale passo si è fermata, l'errore esatto, e **quali passi sono già stati eseguiti con i loro
risultati**, da controllare prima di ripeterli (lo stesso principio di `INTERRUPTED_NOTE` in
`tadamoo/session.py`). Così la persona ottiene comunque ciò che ha chiesto, e un'azione irreversibile già
fatta non viene rifatta alla cieca.

Se il modello porta a termine il compito con una prova del successo, quella traccia è salvata accanto al
fallimento: è la migliore indicazione di come va corretta la ricetta.

Conta come fallimento anche la correzione della persona al messaggio dopo («no, non quello»), con categoria
`corrected`: la ricetta ha fatto la cosa sbagliata o con il parametro sbagliato. Dopo una correzione il
modello di frase usato perde l'esecuzione diretta e torna alla sola offerta al modello.

Contano come fallimento anche la bocciatura del modello nel turno di chiusura (`reviewed`) e lo «Sbagliato»
della persona (`judged_wrong`), che fa partire la correzione senza aspettare la soglia:
[revisione-e-giudizio.md](revisione-e-giudizio.md).

### Fallimenti ripetuti

Dopo 2 fallimenti di seguito della stessa versione (proposta, regolabile) la capacità va in
`quarantined`: non è più cercata né offerta. Parte, fuori dal turno, il lavoro di correzione (`repair.py`).

Il modello riceve:

- la ricetta in uso e lo schema dei parametri;
- per ogni esecuzione fallita: i parametri, il numero del passo, gli argomenti risolti, il testo esatto
  dell'errore o il valore che `expect` ha trovato; per una bocciatura, il motivo scritto dal modello o le
  parole della persona;
- le tracce riuscite arrivate dopo i fallimenti (cosa ha fatto il modello al posto della ricetta);
- gli schemi di oggi degli strumenti usati, se una firma è cambiata.

E risponde, nella stessa forma fissa della generalizzazione, con una nuova versione della ricetta e una
riga su cosa è cambiato e perché (mostrata nell'elenco).

Il codice accetta la correzione solo se:

- cambia argomenti, parametri, catture, `expect` o ordine di passi già provati, oppure adotta passi di una
  traccia riuscita arrivata dopo. Uno strumento o un passo mai visto in una traccia riuscita è rifiutato;
- la nuova versione riproduce le tracce riuscite che devono ancora valere, comprese quelle nuove;
- i test, rigenerati per la nuova versione, passano.

Senza una traccia riuscita dopo i fallimenti, e se l'errore non si spiega con gli argomenti, non c'è di che
correggere: la capacità resta ferma e aspetta. Le richieste successive vanno al modello, e la prima che
riesce fornisce la traccia.

### Dalla correzione all'uso

La versione corretta è `trial` (in prova): non è eseguita. Alla successiva richiesta che l'avrebbe fatta
partire il compito va al modello, e l'harness confronta ciò che il modello ha fatto con ciò che la ricetta
avrebbe fatto (stessi passi utili, stessi argomenti). Se coincidono e c'è la prova del successo, la versione
diventa `active`. Nessuna esecuzione serve a provare una ricetta corretta.

I contatori ripartono a ogni versione. Le versioni precedenti restano (le ultime 10) e dall'elenco si può
tornare a una di esse. Dopo tre correzioni non accettate di seguito la capacità resta ferma finché la
persona non interviene: i tentativi e i loro motivi sono nell'elenco.

## Strumenti che cambiano

Ogni capacità registra la firma di ogni strumento che usa: hash dello schema degli argomenti, classe di
effetto, `outward`. Per uno strumento di un server MCP: l'hash del server nell'indice (`sha`) e lo schema
dello strumento.

La firma è confrontata all'inizio di una conversazione e a ogni ricerca. Se è diversa la capacità va in
`stale` e non è eseguita:

- è cambiato solo lo schema e gli argomenti della ricetta sono ancora validi, e i test passano: torna
  `active` con la firma nuova;
- gli argomenti non sono più validi: parte la correzione, con gli schemi nuovi;
- è cambiata la classe di effetto o `outward`: torna `draft` e deve essere confermata di nuovo da tracce.
  È cambiato ciò che lo strumento fa, non solo come si chiama.

Uno strumento che non c'è più in una conversazione (telefono spento nelle Impostazioni): la capacità
semplicemente non è candidata lì; non cambia stato.

Un servizio esterno che cambia senza che cambi lo strumento si vede solo eseguendo: è il percorso dei
fallimenti sopra.
