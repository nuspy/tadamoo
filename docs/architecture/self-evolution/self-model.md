# Modello di sé, auto-analisi, auto-scoperta

Tutto quello che è in questa pagina legge soltanto. Si può costruire e usare senza accendere mai
l'auto-programmazione.

## Modello di sé

Un archivio su disco, rifatto da codice, che dice cosa TaDaMoo è in questo momento. Non sta nel contesto del
modello: il prompt porta una riga («il modello di te stesso si legge con `self_model`»), il resto si chiede.

**Dove.** `<dati>\self\model.sqlite` più un'esportazione leggibile `<dati>\self\model\*.json`, fuori dal
repository. Una riga per **versione** (commit e identificativo della build), così due versioni si confrontano.

**Cosa contiene.** Ogni voce ha un tipo, un nome, il file che la definisce, da dove è stata letta e quando.

| Tipo | Letto da | Come |
|---|---|---|
| modulo, classe, funzione | sorgenti Python, C#, C++, JS | `repomap.py` (`ast` e righe d'inizio) |
| import tra moduli | sorgenti | `repodiagram.py` |
| chiamata tra funzioni | sorgenti Python | nuovo, con `ast`: chiamate risolte per nome; le non risolte restano segnate come tali |
| strumento dell'agente | registro in esecuzione | nome, descrizione, classe d'effetto, modulo che lo registra |
| rotta HTTP e pagina | `serve/handler.py`, `serve/web/` | tabella rotta, funzione, file della pagina |
| funzione attesa | `serve/tests/test_gui_features.py`, `BASALT_PLUS_FEATURE_TESTS`, `docs/roadmap.json` | lettura diretta |
| test | cartelle `tests/`, `serve/tests/`, `voice/tests/`, CTest | file, nomi, moduli importati |
| abilità, plugin, server MCP, mod | `capabilities.py` | l'indice esistente, per riferimento |
| agente e orchestrazione | `swarm/`, `roles.py`, `council.py`, `scheduler.py` | ruoli, limiti, chi avvia chi |
| memoria | `memory.py`, `personal_memory.py`, `past.py`, `lessons.py`, `compaction.py` | archivi, posizione, dimensione |
| impostazione e vincolo | file JSON nella cartella dati, `data/flags.toml`, livelli di permesso | nome, valore, chi lo legge |
| dipendenza esterna | `uv.lock`, `pyproject.toml`, `third_party/`, `tools/vendored` | nome, versione, chi la importa |
| ambiente | `environment.py`, `serve/hardware.py` | sistema, GPU, Python, percorsi |
| processo | supervisore, server, motore, servizio vocale, helper del desktop, icona | chi avvia chi, con quale comando, porta |

**Aggiornamento.** Un comando (`python -m tadamoo.selfmodel build`) rifà tutto da zero in pochi secondi, senza
modello. Parte all'avvio del server quando il commit o la data dei file è cambiata, e dopo ogni installazione.
Una voce che non si riesce a leggere viene scritta come «non letta», mai indovinata.

**Interrogazione.** Uno strumento di sola lettura, `self_model`, con poche forme: `where(nome)` dice il file e
la riga; `owns(capacità)` dice i moduli responsabili; `callers(funzione)` e `callees(funzione)`; `tests(file)`;
`diff(versione_a, versione_b)`; `search(testo)` sull'indice. Stessa cosa da HTTP (`GET /api/self/...`) per una
pagina in Impostazioni.

**Limite dichiarato.** Il grafo delle chiamate di un linguaggio dinamico è incompleto: registri, nomi costruiti
a pezzi e chiamate HTTP tra processi sfuggono all'`ast`. Per questo il modello di sé tiene anche le tabelle
esplicite (strumenti, rotte) e l'analisi d'impatto usa i test come seconda fonte.

## Auto-analisi

Un insieme di letture sul modello di sé e sui registri di lavoro. Ogni lettura produce **riscontri**: un fatto,
la prova (file, riga, conteggio), una gravità e, se c'è, una proposta. Quasi tutte sono codice puro; il modello
serve solo per spiegare e ordinare.

| Lettura | Fonte | Modello |
|---|---|---|
| Funzioni attese senza codice, o con codice ma senza pagina | catalogo delle funzioni contro rotte e strumenti | no |
| Strumenti mai chiamati, o chiamati e quasi sempre falliti | tracce, registro delle chiamate, `outcomes.jsonl` | no |
| Messaggi d'errore ricorrenti e file che li generano | tracce più ricerca del testo nei sorgenti | no |
| Doppioni: funzioni con lo stesso compito in due moduli | nomi, firme, corpo simile | piccolo, per confermare |
| Colli di bottiglia | `step_log`, tempi delle chiamate, `llm_usage_log.jsonl` | no |
| Moduli fragili: molto usati, poco provati, spesso cambiati | grafo, test, storia di git | no |
| Task falliti e perché | lezioni, tracce, esito del controllo di fine turno | piccolo, per la causa |
| Dati cambiati aggirando il programma | scritture della shell nella cartella dati | no |
| Capacità ottenibili con poco | vedi auto-scoperta | grande |
| Giudizio su una modifica proposta | vedi [self-programming.md](self-programming.md) | grande, separato |

**Quando gira.** A richiesta (uno strumento `self_analyze` e una pagina), e a tempo come routine dello
`scheduler` nelle ore in cui la GPU è libera. Il confronto tra capacità attese e reali è la lettura periodica
principale. Non parte mai accanto alla voce dal vivo né mentre un modello si carica.

**Le domande dell'utente.** «Quali sono i tuoi limiti», «cosa non usi», «cosa potresti fare con una piccola
modifica»: la risposta si compone dai riscontri salvati, non dalla memoria del modello. Ogni frase della
risposta porta il riscontro da cui viene; un riscontro vecchio dice la sua data.

**Limite dichiarato.** L'auto-analisi vede i difetti che lasciano una traccia. Un comportamento sbagliato che
non produce errori (una risposta peggiore, un passo inutile) si vede solo con il confronto su task fissi.

## Auto-scoperta

Esplora senza aspettare un fallimento. Tre generatori di idee, poi un solo ordinamento.

1. **Combinazioni.** Coppie di strumenti o capacità mai usate insieme, dove l'uscita di una è l'ingresso
   dell'altra (dai tipi dichiarati dagli strumenti). Solo codice.
2. **Ripetizioni.** Sequenze di chiamate che tornano uguali in molti task: è già il lavoro di `learned/`
   (schede di convenienza). Qui si leggono e basta.
3. **Mancanze.** Richieste finite con «non ho uno strumento per», strumenti di sola lettura senza il gemello
   che scrive (l'episodio dei contatti), capacità presenti nell'indice online e non installate
   (`discovery/`). Il modello grande legge l'elenco e propone.

Ogni idea diventa una **scheda di opportunità** nel registro: cosa, perché, prove, a quale classe di rischio
apparterrebbe la modifica, moduli toccati (dal modello di sé), costo stimato in file e test, beneficio atteso
con la misura che lo dimostrerebbe. L'ordine viene da quattro numeri dichiarati (utilità, complessità, rischio,
beneficio), ognuno con la sua spiegazione: nessun punteggio unico nascosto.

Una scheda non diventa mai lavoro da sola. Resta nel registro finché l'auto-programmazione, nel modo
consentito, la prende, oppure finché tu la scarti (e il motivo resta scritto).

```mermaid
flowchart TD
    SRC["Sorgenti, registro degli strumenti, catalogo delle funzioni, capacità"] --> BUILD["tadamoo.selfmodel build (solo codice)"]
    BUILD --> DB["Modello di sé: model.sqlite, una versione per commit"]
    LOGS["Tracce, esiti, lezioni, costi, registro delle chiamate"] --> AN["Auto-analisi: letture in codice"]
    DB --> AN
    AN --> FIND["Riscontri con prova"]
    DB --> DISC["Auto-scoperta: combinazioni, ripetizioni, mancanze"]
    LOGS --> DISC
    FIND --> REG["Registro delle evoluzioni"]
    DISC --> CARD["Schede di opportunità ordinate"] --> REG
    REG --> ASK["Risposte alle domande sui propri limiti"]
    REG --> GUI["Pagina in Impostazioni: riscontri, schede, storia"]
```
