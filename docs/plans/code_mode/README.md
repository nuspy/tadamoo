# Code Mode: piano di realizzazione (voce 115 della roadmap)

Piano scritto il 2 dicembre 2026, in sola lettura sul master `6289dd5e5`. Non è costruito niente.

## Cosa cambia, in breve

Oggi il modello chiama uno strumento, torna dal modello, legge il risultato, chiama il successivo. Ogni risultato intermedio resta nel contesto.

Con Code Mode:
- il modello vede gli strumenti e le fonti di dati come funzioni Python tipizzate;
- scrive un breve script che le concatena;
- lo script gira in un processo separato, come già fanno `run_code` e gli script delle skill personali;
- ogni chiamata dello script torna all'harness e passa dallo stesso cancello delle chiamate dirette, con gli stessi permessi, approvazioni, Rule of Two, hook, mod e audit;
- al modello torna solo il risultato finale dello script.

La base esiste già. Gli script delle skill personali chiamano gli strumenti con righe JSON sulle pipe, e ogni chiamata passa dal cancello dell'agente:
- `tadamoo/personal_skills/runner.py`;
- `runtime/tadamoo_skill.py`;
- `hosting.py:42`.

Code Mode riusa quel protocollo. Il cambiamento è che le chiamate dello script non entrano nei messaggi del modello: è il modello di `AgentLoop.run_for_app` (`tadamoo/agent_loop.py:725`).

## File del piano

- `01_inventario.md`: per ogni fonte (strumenti, skill, mod, MCP, connettori, plugin, memorie, sessioni), dove entra oggi nel prompt e cosa la sostituisce.
- `02_architettura.md`: lo strumento `run_script`, il cancello, le firme Python, `tool_help`, la visibilità delle chiamate.
- `03_misura.md`: come si misurano chiamate, token, cache, tempo e compattazioni prima e dopo; i dati già misurati.
- `04_qualita_ab.md`: l'A/B su compiti veri, su Qwen e su Flash-Next; dove Code Mode aiuta e dove può peggiorare.
- `05_freschezza_catalogo.md`: funzioni di interrogazione dal vivo al posto delle iniezioni; il catalogo che si aggiorna da solo senza toccare la cache del prompt.
- `06_fasi_test.md`: fasi, file da toccare, test sull'app vera, passi di misura e di A/B.

Legenda:
- **[V]**: verificato nel codice o sui dati;
- **[I]**: ipotesi da verificare;
- **misurato** e **stimato** per ogni numero.

## Guadagni attesi e su cosa si basano

**Giri dal modello in meno.**
- Nelle 29 storie di chat ancora su disco ci sono 1.553 turni del modello con strumenti e 1.930 chiamate, cioè 1,24 chiamate per turno. 290 turni (19%) avevano già più di una chiamata. **misurato**
- Nelle stesse storie ci sono 66 catene di almeno due turni consecutivi di sole letture, per 281 turni in tutto. Uno script per catena ne toglierebbe al massimo 215, cioè il 14% dei turni con strumenti. **misurato** sulle catene; il risparmio è **stimato**.
- Sui dati dell'audit della settimana 24/11–1/12 (582 chiamate in 69 catene, dato della sessione TaDaMoo) il tetto è circa 513 giri se ogni chiamata fosse un turno. Corretto con 1,24 chiamate per turno diventa circa 400. **stimato**
- Sulle 2.273 chiamate dell'executor su Qwen più le 3.629 locali è circa il 7%. In pratica, come dice la stima di TaDaMoo, contiamo la metà del tetto. **stimato**

**Token per giro risparmiato.**
- Ogni giro in meno non rimanda il prompt intero: in media 106.000 token su Qwen, il 97% in cache, quindi circa 3.200 non in cache, più circa 975 di risposta. **stimato** dalle medie misurate da TaDaMoo.
- Il guadagno più grosso in denaro e tempo viene dalla parte non in cache e dalla latenza del giro, non dai token in cache.

**Contesto più piccolo.**
- I risultati intermedi restano fuori. Nelle storie salvate:
  - `read_file`: mediana 3.770 caratteri, media 7.842 (306 risultati);
  - `search_code`: mediana 1.800 (108);
  - `browse_url`: media 1.116 (53);
  - `search_web`: circa 1.700–2.300 (37).
- **misurato**. È una sottostima, perché le storie possono essere già mascherate dopo una compattazione.
- Ogni risultato tenuto fuori alleggerisce tutte le richieste successive della chat e allontana la compattazione: 205 record `compaction` in tutti gli audit su disco, **misurato**.

**Prompt fisso più corto**, solo dopo l'A/B:
- oggi 51 strumenti fanno circa 38.800 caratteri, circa 10.000 token **stimati** (misura di TaDaMoo);
- con più strumenti a freddo, e le firme disponibili dentro lo script, la lista si accorcia;
- la riga di Code Mode aggiunge circa 600–900 caratteri. **stimato**

Il guadagno vero si misura con la fase 0 e con l'A/B (`03_misura.md`, `04_qualita_ab.md`). I numeri sopra sono il tetto e la base, non il risultato.

## Domande aperte per l'utente

1. **Cosa può fare lo script da solo.** Si consiglia l'opzione B (`02_architettura.md` §2).
   - A: Python libero come `run_code`. In quel caso lo script ha la categoria `shell` e, ai livelli che chiedono, chiede una volta per script.
   - B: script di sole chiamate. Lo script calcola e chiama funzioni ma non apre file, rete o programmi da solo: tutto passa dagli strumenti. Lo script non ha una categoria sua e ogni effetto passa dal cancello come oggi.
2. **Memorie: iniettate o richiamate?** Oggi le note arrivano in coda quando il tema cambia. Si può mandare una sola riga con quante note ci sono e lasciare che il modello le chieda (`notes.search`, `me.recall`). Si consiglia di decidere dopo l'A/B, con una via di mezzo come candidato (`05_freschezza_catalogo.md` §1).
3. **`ai()` dentro lo script.** Le skill personali lo hanno: è una chiamata al modello per capire un testo, per esempio riassumere ogni pagina in un ciclo. Aggiunge chiamate. Si consiglia di lasciarlo fuori dalla prima versione e provarlo come braccio a parte dell'A/B.
4. **Code Mode acceso di default** per tutte le rotte dopo l'A/B, o una scelta per rotta nelle impostazioni di inferenza. La decisione 1 dice che vale per ogni modello; il valore di default resta da decidere.
5. **L'A/B su Flash-Next usa la GPU**: serve il tuo via e un orario (coda diurna).
6. **Soglie per «almeno buono quanto prima»**: in `04_qualita_ab.md` §4 c'è una proposta, da confermare o cambiare.
7. **Testo degli script**: se tenerlo intero nella cartella della chat (consigliato, per rileggere e farne una skill) o solo come hash nell'audit, come oggi per gli argomenti.
