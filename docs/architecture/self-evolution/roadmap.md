# Componenti, fasi, costo

## I moduli

Dei tredici nomi proposti, otto restano moduli a sé, tre si uniscono ad altri, due stanno nello strato di
controllo. Unire dove la separazione non porta un confine vero: meno file, stessa funzione.

| Modulo | Sorte | Motivo |
|---|---|---|
| SelfModel | modulo | è la base di tutto il resto |
| SelfAnalysis | modulo | sempre attivo, sola lettura |
| SelfDiscovery | dentro SelfAnalysis, come gruppo di letture | stessa fonte, stesso registro, stesso orario |
| SelfEvaluation | dentro SelfAnalysis | è `eval/` più `replay.py` usati prima e dopo |
| ImpactAnalyzer | modulo | giudice separato dall'autore: il confine è il punto |
| EvolutionRegistry | modulo | l'unico stato condiviso |
| EvolutionPlanner | dentro il registro, come ordinamento | ordinare schede non chiede un processo suo |
| SelfProgramming | modulo | il percorso; spento di default |
| PermissionManager | strato di controllo | deve stare dove il modello non scrive |
| GitCheckpointManager | modulo | nella copia di auto-sviluppo |
| BuildManager | modulo | costruisce e prova la candidata |
| UpdateSupervisor | strato di controllo (supervisore esteso) | chi sostituisce non è chi viene sostituito |
| RollbackManager | strato di controllo | deve funzionare con il server rotto |

### Scheda di ogni modulo

| Modulo | Compiti | Interfaccia | Dipende da | Dati | Come gira | Se si guasta |
|---|---|---|---|---|---|---|
| SelfModel `tadamoo/selfmodel/` | leggere sorgenti, registri, cataloghi; tenere una versione per commit | `build()`, `where`, `owns`, `callers`, `callees`, `tests`, `diff`, `search`; strumento `self_model`; `GET /api/self/model` | `repomap`, `repodiagram`, registro degli strumenti, `capabilities` | `<dati>\self\model.sqlite` | all'avvio e dopo un'installazione, solo codice | resta l'ultima versione buona, segnata come vecchia |
| SelfAnalysis `tadamoo/selfanalysis/` | letture, riscontri, opportunità, confronto prima e dopo | `run(letture)`, `findings()`, `compare(a, b)`; strumento `self_analyze` | SelfModel, tracce, `lessons`, `learned`, `eval`, `replay` | riscontri nel registro | a richiesta e come routine | una lettura fallita non ferma le altre |
| ImpactAnalyzer `tadamoo/selfimpact/` | impatto di un diff, classe di rischio, rapporto | `analyze(diff, criteri) -> rapporto` | SelfModel, test, fornitore del giudice | `<dati>\self\reports\` | per modifica, in un contesto suo | nessun rapporto, quindi nessun passo avanti |
| EvolutionRegistry `tadamoo/evolution/` | capacità per versione, limiti, schede, proposte, rifiuti, modifiche, misure, ritorni | `add`, `transition`, `history`, `ask(domanda)`; `GET /api/self/registry` | SQLite | `<dati>\self\registry.sqlite`, solo aggiunte | chiamato dagli altri | file bloccato: l'operazione che lo chiedeva si ferma |
| SelfProgramming `tadamoo/selfprogram/` | il percorso in undici passi | `propose(scheda)`, `status(id)`; comandi in chat | tutti i precedenti, GitCheckpointManager, BuildManager | stato nel registro | una conversazione dedicata nella copia di auto-sviluppo | si ferma al passo, riprende dal registro |
| GitCheckpointManager | stato del tuo repository, ramo, marcatori, commit, revert | `preflight()`, `begin(id)`, `commit(id, righe)`, `revert(id)` | git | il clone | chiamate brevi | non scrive mai senza un `preflight` riuscito |
| BuildManager | cartella di versione, manifesto, test, server di prova | `build(commit) -> candidata`, `verify(candidata)` | `compile_and_package.ps1`, test, `doctor` | cartella delle versioni | processo in background | candidata scartata |
| Strato di controllo (supervisore) | modo, sì, installazione, osservazione, ritorno, registro | comandi sul canale del supervisore: `install`, `confirm`, `rollback`, `policy` | nulla del server | `policy.json`, `current.json`, `install.json`, registro | servizio | il server resta sulla versione attiva |

### Limiti del disegno

- Il modello di sé descrive la struttura, non il comportamento: sapere chi chiama chi non dice se la risposta
  è migliore.
- La copia di auto-sviluppo è una seconda copia dei sorgenti: è una sola e fissa, ma resta una cosa in più da
  tenere allineata. La catena dei rami la rende semplice da seguire e meno semplice da prendere a pezzi.
- Con il solo grado «avviso» i divieti fermano l'errore in buona fede, non una shell usata apposta.
- La cartella delle versioni occupa spazio a ogni build.
- Lo strato di controllo imposto dal sistema è incompatibile con il codice al livello `admin`.

## Fasi

Punteggi da 1 (basso) a 5 (alto). L'ordine segue le dipendenze. Fino alla fase 7 compresa il modello non
scrive codice di TaDaMoo.

| Fase | Contenuto | Valore | Complessità | Rischio | Dipende da | Beneficio |
|---|---|---|---|---|---|---|
| 0 | Misura di partenza: la prova di riproduzione (`tests/self_repro/`), prima di toccare prompt e permessi | 4 | 2 | 1 | — | il «prima» con cui confrontare ogni fase che cambia il comportamento |
| 1 | Avviso: identificativo della versione esposto, regole sui sorgenti nel programma, le scritture sui sorgenti e (dalla shell) nella cartella dati entrano nel registro | 4 | 1 | 1 | 0 | l'episodio del 7 dicembre diventa un fatto registrato |
| 2 | Separazione di programma e sorgenti: cartelle di versione su D, puntatore, supervisore che legge il puntatore, ritorno dopo cadute ripetute | 5 | 4 | 4 | — | serve anche ai tuoi rilasci a mano; senza, non esiste una versione a cui tornare |
| 3 | Copia di auto-sviluppo (`E:\Projects\basalt-autodevelop`): clone, remoto `autodev` nel tuo repository, catena dei rami, unione di `master` nella catena (GitCheckpointManager) | 4 | 2 | 2 | — | il passaggio tra le due copie esiste e si prova a mano prima che il modello lo usi |
| 4 | SelfModel e strumento `self_model`, pagina di sola lettura | 5 | 2 | 1 | 1 | il modello smette di ricostruirsi a ogni conversazione |
| 5 | EvolutionRegistry, SelfAnalysis con le letture in solo codice | 5 | 3 | 1 | 4 | elenco vero di limiti e opportunità, storia consultabile |
| 6 | ImpactAnalyzer e rapporto; le due voci nuove nell'elenco delle funzioni (chi scrive, chi giudica) | 4 | 3 | 1 | 4 | il rapporto esiste prima che il modello scriva una riga; si usa anche sui diff scritti da te |
| 7 | BuildManager, server di prova, installazione dal supervisore | 4 | 3 | 3 | 2, 3 | candidata costruita e provata senza toccare ciò che gira |
| 8 | SelfProgramming per la classe 1, modo «autorizzazione richiesta», con il sì legato al diff | 4 | 4 | 3 | 5, 6, 7 | prima modifica completa (lo strumento che scrive un contatto) |
| 9 | Auto-scoperta con il modello grande; confronto prima e dopo; la prova di riproduzione rifatta | 3 | 3 | 1 | 5, 8 | proposte prima dei fallimenti; il «dopo» della fase 0 |
| 10 | Classe 2, modo «a richiesta»; autonomia per la classe 1 dopo il numero di modifiche riuscite che scegli | 3 | 3 | 4 | 8 | meno attese |
| 11 | Installazioni distribuite: il setup porta git e la copia, chiede la cartella; pull request su richiesta della persona | 3 | 4 | 3 | 8 | la funzione esce da questo PC |

Le fasi 2, 3 e 4 non dipendono l'una dall'altra e possono procedere insieme. La fase 2 è la più rischiosa tra le
prime perché cambia come parte il programma: va provata con il rilascio a mano prima di affidarle qualcosa.
Lo strato di controllo imposto dal sistema operativo non è in programma (deciso: per ora solo il grado «avviso»).

**Prova di ogni fase.** Sul programma avviato, da uno script che giudica da solo: per la fase 6 il caso di
prova è una modifica di classe 1 con esito noto, e in più tre guasti messi apposta (test rosso, versione che
non parte, versione che cade dopo due minuti) per vedere il ritorno indietro.

## Costo di calcolo e modelli

| Lavoro | Quanto spesso | Con cosa |
|---|---|---|
| Costruire il modello di sé | a ogni cambio di commit | solo codice, secondi di CPU |
| Letture dell'auto-analisi | a richiesta, e una volta al giorno | solo codice |
| Conferma di un doppione, causa di un task fallito, testo di una scheda | decine di chiamate brevi al giorno | la sessione tecnica (`side.py`) o il modello locale piccolo |
| Auto-scoperta | una volta alla settimana, o a richiesta | modello grande, un contesto suo |
| Scrivere una modifica | per modifica | il modello della conversazione, al livello di ragionamento più alto, come già per mod e abilità |
| Giudicare l'impatto | per modifica | un modello diverso dall'autore per la classe 2 e oltre |
| Test e server di prova | per modifica | CPU; nessuna GPU finché il motore resta fuori |

Chi scrive e chi giudica sono due voci nuove dell'elenco delle funzioni (`tadamoo/llm/functions.py`, pagina
Modelli > Providers): `self_author` e `self_judge`, ognuna con il suo fornitore come le altre quindici. Una
modifica di classe 2 non procede se le due voci portano allo stesso modello dello stesso fornitore. Il
livello di ragionamento di ognuna sta in `function_levels.py` (`fx_self_author`, `fx_self_judge`,
`fx_self_analysis`, `fx_self_discovery`) e il costo compare in `llm_usage_log.jsonl` sotto il loro nome.

Il costo che conta non è il calcolo: è la tua lettura dei rapporti. Per questo la classe 1 e il rapporto
generato in gran parte da codice vengono prima di tutto il resto.
