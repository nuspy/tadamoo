# 3. Misura dell'efficienza, prima e dopo

## 3.1 Cosa c'è già

**Log d'uso** `%APPDATA%/TaDaMoo/llm_usage_log.jsonl` (`tadamoo/llm/usage.py:41`).
- Una riga per chiamata al modello con: tempo di fine, provider, modello, funzione, prompt, completion, cached.
- Ha anche `session` e `request` (`tadamoo/calltag.py`). **[V]**
- Si scrive in due punti:
  - le rotte cloud in `tadamoo/llm/client.py:457`;
  - il motore locale in `serve/service.py:2009`.
- Il 2 dicembre, 1.293 righe su 6.129 avevano già `request`. **misurato** Le righe più vecchie non si possono attribuire a una richiesta.

**Audit dell'harness** `%APPDATA%/TaDaMoo/harness/*/audit.jsonl`.
- Un record per chiamata a strumento, con `_session` e `_request`, durata, esito e permesso (`tadamoo/audit.py:112`, `call_details`). **[V]**
- Manca la dimensione del risultato. **[V]**
- Ci sono anche i record `compaction`, con token prima e dopo (`agent_loop.py:1487`): 205 su tutti gli audit su disco. **misurato**

**Storie delle chat** `journal/sessions/<id>/history.json`: contengono i risultati degli strumenti, quindi danno le dimensioni a posteriori. Il limite è che dopo una compattazione i risultati vecchi sono mascherati.
- Misurato così il 2 dicembre sulle 29 storie su disco:
  - `read_file`: 306 risultati, mediana 3.770 caratteri, media 7.842, massimo 40.097;
  - `shell_command`: 624 risultati, mediana 593;
  - `search_code`: 108 risultati, mediana 1.800;
  - `read_document`: 56 risultati, mediana 1.744;
  - `run_code`: 96 risultati, mediana 551;
  - `browse_url`: 53 risultati, mediana 694;
  - `search_web`: 37 risultati, mediana 2.325.
- Nelle stesse storie: 1.553 turni del modello con strumenti, 1.930 chiamate, 290 turni con più di una chiamata, 66 catene di almeno due turni consecutivi di sole letture (281 turni). **misurato**

## 3.2 Cosa aggiungere (fase 0, senza cambiare il comportamento)

1. **Dimensione dei risultati nell'audit.**
   - `call_details` riceve `result_chars`: i caratteri del risultato dopo `_stringify`, cioè quello che il modello avrebbe letto.
   - Si passa da `proceed` in `agent_loop.py:886`.
   - Con Code Mode, anche `script: <id>` e `in_context: false` per le chiamate dello script.
2. **Durata della chiamata al modello nel log d'uso.**
   - Un campo `ms` in `UsageLog.record`, misurato attorno alla chiamata in `client.py:457` e `service.py:2009`.
   - Oggi c'è solo il tempo di fine.
3. **Report per richiesta**, che unisce i due log su `(session, request)`.
   - Esteso da `usage.py:74` `report`, che raggruppa già le righe per richiesta.
   - Per ogni richiesta della persona dà:
     - chiamate al modello (per funzione: executor, technical, memory_rank, longform…);
     - prompt, completion, cached;
     - prompt massimo;
     - tempo dalla prima all'ultima chiamata;
     - somma dei `ms`;
     - chiamate a strumenti dirette e dentro script;
     - caratteri dei risultati entrati nel contesto e rimasti fuori;
     - compattazioni.
   - Si legge dalla pagina Usage di Models > Providers, che già mostra `requests`.

Nessuna di queste aggiunte cambia cosa vede il modello. Si possono unire subito, e una settimana d'uso normale dà la base pulita.

## 3.3 Le chiamate che l'audit non copre

L'audit dell'harness vede solo le conversazioni dell'agente. L'executor però è chiamato anche da:
- il planner;
- Telegram;
- le revisioni;
- le parti dei testi lunghi;
- le funzioni laterali (technical, memory_rank, router).

**Regola del report:**
- il denominatore di Code Mode sono solo le chiamate executor che hanno `session` e una richiesta con almeno una chiamata a strumento in quella sessione;
- il resto si conta a parte, come «fuori dal perimetro», e deve restare uguale tra prima e dopo: è il controllo.

Le parti dei testi lunghi (`tadamoo/longform.py`) non usano strumenti tra una parte e l'altra, quindi Code Mode non le tocca. **[I]**, da confermare con il report: le loro righe devono restare uguali.

## 3.4 Le metriche

Per richiesta, per modello e per classe di compito (`04_qualita_ab.md` §2):

- **chiamate al modello** (executor nel perimetro);
- **token di prompt**: totale, in cache, non in cache. Contano soprattutto quelli non in cache, che sono costo e tempo;
- **token di completion**;
- **prompt massimo**: dice quanto cresce il contesto;
- **tempo**: dalla richiesta della persona all'ultima risposta, più la somma dei `ms` del modello e la somma delle durate degli strumenti;
- **compattazioni** per richiesta e per chat;
- **caratteri di risultati intermedi** rimasti fuori dal contesto (con Code Mode) contro quelli entrati (senza);
- **uso di Code Mode**: script per richiesta, chiamate per script, script falliti, giri per correggere uno script.

## 3.5 Prima e dopo: come confrontare

**Il confronto principale è l'A/B controllato** di `04_qualita_ab.md`: stessi compiti, stessa cartella, stesso modello, con e senza `run_script`.

**L'uso reale prima e dopo** (una settimana con Code Mode spento e una acceso) è solo un controllo di contorno. Le settimane non hanno gli stessi compiti, quindi si guardano i rapporti per richiesta e per classe, non i totali.

**Lettura del risultato:**
- risparmio di giri = chiamate executor per richiesta senza meno con;
- risparmio di token = prompt non in cache + completion per richiesta;
- il prompt in cache si riporta a parte;
- la stima di partenza (README) è il tetto: 215 giri sulle 29 storie, circa 400 sulla settimana dell'audit, **stimati**.

## 3.6 Cosa serve per calcolare la base della settimana 24/11–1/12 senza codice nuovo

Si può fare subito, in sola lettura sui file di `%APPDATA%/TaDaMoo`:
- catene di sole letture per turno (non per chiamata) dalle storie, già fatto sopra;
- dimensioni dei risultati dalle storie, già fatto sopra;
- prompt medio e quota in cache per funzione e provider dal log d'uso (misura di TaDaMoo).

Non si può fare senza la fase 0:
- le dimensioni dei risultati per le chat già cancellate;
- la latenza per chiamata;
- l'unione fra audit e uso per le righe senza `request`.
