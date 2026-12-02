# 1A. Inventario di Impostazioni: Generale, Inferenza, Modelli e capacità, Skill, Knowledge, Cloud e privacy, Telefoni, Rete

Letto nel codice il 2 dicembre 2026 (`serve/web/index.html` righe 1183-1419, `subtabs.js`, gli script di ogni sezione).
Le etichette sono quelle italiane di `i18n.js`. Tra parentesi lo script che disegna la sezione.

La barra di Impostazioni ha 15 voci (`subtabs.js:20-35`), in quest'ordine:
Generale, Inferenza, Modelli e capacità, Skill, Knowledge, Cloud e privacy, Telefoni, Rete, Memorie, Personalità, Ricerca web, Voce/Avatar, Benchmark, Admin, Portafoglio.
- Portafoglio non è una sezione di Impostazioni: è una vista sua (`view-wallet`) che la barra apre.
- Solo Voce/Avatar ha una seconda barra sotto (Comune, Voce, Telefono, Avatar, Riunioni, Chat).
- In italiano «Knowledge» non è tradotta (`sub.knowledge`), mentre la scheda principale si chiama «Conoscenza» (`tab.rag`).

## Generale (10 sezioni)

1. **Lingua** (`index.html:1184`): Automatica, Italiano, English.
2. **Dimensione dell'interfaccia** (`index.html:1197`): dimensione di testo e controlli.
3. **Controlli prima che una risposta finisca** (`gate.js`):
   - comandi di controllo del progetto;
   - quando girano;
   - correzioni consentite;
   - avviso prima che un limite finisca e ultimo resoconto;
   - chiudi il turno su un errore che l'attesa non cura;
   - mostra nella chat cosa controlla l'harness.
4. **Riga di comando** (`terminal.js`): prefisso, colore della risposta, server, chiave, **livello che il terminale chiede**.
5. **Impostazioni di inferenza: il Machine Default** (`infdefault.js`). Apre lo stesso pannello delle impostazioni della Chat (`chatset.js`), legato al preset «Machine Default»:
   - campionamento;
   - ragionamento;
   - lunghezza dell'output;
   - stringhe di stop;
   - prompt di sistema;
   - output strutturato;
   - politica del contesto;
   - preset con nome.
6. **VRAM prestata ad altre funzioni** (`vrambroker.js`): una riga di stato, solo lettura.
7. **Lavori pesanti: immagini e video** (`heavyjobs.js`): livello (chiedi, permetti, mai) e provider per le conversazioni mentre il modello locale dorme.
8. **Immagini e video** (`media.js`): una riga di stato, solo lettura.
9. **Dove si tengono le conversazioni** (`sessionsbase.js`): cartella della Chat e cartella di Agentic coding (controlla, sposta).
10. **Memoria e avvio** (`settings.js`):
    - RAM e commit lasciati agli altri programmi (%);
    - conta il massimo del file di paging come memoria disponibile;
    - offri la configurazione guidata all'avvio.

## Inferenza (5 sezioni)

1. **Analisi del prompt** (`promptswitch.js`, `optimize.js`):
   - interruttore Spento / Regole / Completo;
   - casella «Ottimizza il prompt».
   Gli stessi due controlli stanno anche nella barra della Chat (`index.html:524-525`).
2. **Domande e suggerimenti** (`intake.js`):
   - suggerisci cosa scrivere dopo;
   - riprova con un ragionamento più basso;
   - interrompi una risposta che si ripete;
   - conversazione più lunga per le chiamate extra (token);
   - una nota sullo stato della sessione tecnica.
3. **Sessione tecnica: cosa la usa** (`sideuses.js`): finestra con ogni uso, il suo interruttore, le sue istruzioni per il modello e i suoi contatori.
4. **Controllo della lingua** (`langcheck.js`):
   - elenco lingua → provider → nome del modello;
   - proponi il controllo dopo una traduzione.
5. **Riassumi un testo** (`summarylevels.js`): testo o file, livello, lingua, bottone Riassumi. **È un'azione, non un'impostazione.**

## Modelli e capacità (4 sezioni)

1. **Parametri di caricamento** (`index.html:1206`): stato del modello caricato e bottone «Apri il Loader». Nessun controllo.
2. **Cartelle dei modelli** (`models.js:223`):
   - le cartelle;
   - il modello predefinito del server.
3. **Capacità e analisi visiva** (`capabilities.js`):
   - albero di skill, plugin e server MCP con Accendi/Spegni/Rimuovi;
   - accesso OAuth dei server MCP;
   - **analisi visiva**: chi guarda le immagini;
   - **cartelle di skill**;
   - **App MCP**: dove si apre un'app, cosa succede quando un'app chiama uno strumento, app viste;
   - **cerca online**: fonti interrogate, marketplace di plugin, punteggio minimo, pesi, installa da solo il migliore;
   - richieste di installazione dell'agente (installa, rifiuta);
   - cose installate da TaDaMoo.
4. **Importati: skill, plugin, server MCP e piani** (`imported.js`): importa, verifica, reimporta, elimina la copia.

## Skill (1 sezione)

**Skill** (`skills.js`): installa (dall'elenco, da cartella, GitHub o pagina web), accendi/spegni, aggiorna, rimuovi.
Lo stesso componente si apre anche dentro una conversazione con `/install-skill`.

## Knowledge (1 sezione)

**Knowledge: impostazioni generali** (`ragsettings.js`):
- **Lettura**: Docling, dispositivo, brani che sembrano istruzioni;
- **Ricerca semantica**: accesa/spenta, modello di embedding, riordino, pesi, soglie, libera la GPU dopo, cartella dei modelli, ambiente degli embedding;
- dove si tengono le immagini;
- PostgreSQL proprio.

## Cloud e privacy (1 sezione)

**Filtro nel cloud e privacy** (`plans.js:1589`). Riguarda solo il filtro degli eventi del planner (Jev):
- consenti il filtro nel cloud;
- chiave di Jev;
- probabilità di blocco che sveglia il modello;
- quando il filtro sveglia il modello;
- secondi di attesa;
- eventi per richiesta;
- pseudonimi prima dell'invio;
- campi del piano che possono partire;
- applica le modifiche in automatico tranne persone, prenotazioni e risorse non controllate;
- valuta da sola gli eventi in arrivo;
- fonti di eventi (JSON).

Il nome della voce promette più di quello che c'è. Le altre scelte di privacy stanno altrove:
- note personali verso i modelli esterni: in Memorie;
- consenso per provider: in Modelli > Providers;
- conversazioni private: nella barra della Chat.

## Telefoni (1 sezione)

**Telefoni** (`mobile.js`), in quattro passi:
1. Tailscale su questo PC: installa, collega, accedi.
2. Lascia collegare i telefoni:
   - interruttore;
   - **Ascolta su** (Tailscale, tutte le interfacce, un IP), salvato in `remote.json` (`serve/remote.py:365`).
3. Una chiave per ogni telefono: crea, durata, mostra il codice, rinnova, togli.
4. Cosa può avviare un telefono:
   - il telefono sceglie da solo;
   - **modalità più permissiva**;
   - **regole di permesso**.

## Rete (1 sezione)

**Rete** (`network.js`, `serve/network_api.py`):
- **Ascolta su**: indirizzo e **porta** (`server.host`, `server.port`);
- nomi: nome pubblico, nomi host ammessi, schema;
- prova di un indirizzo;
- chiave del server: cambia;
- impostazione passo per passo.
