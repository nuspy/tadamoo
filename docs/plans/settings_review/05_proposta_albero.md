# 5. La proposta: albero dei menu

## 5.1 La regola che decide dove va una cosa

1. **Un'area con una scheda principale tiene lì anche le sue impostazioni.** Sono Modelli, Connettori, Conoscenza, Contatti, Piani e Voce.
   - Chi lavora con i modelli trova tutto in Modelli.
   - Chi lavora con la voce trova tutto in Voce.
2. **Impostazioni tiene ciò che è trasversale**, cioè quello che vale per tutta l'app o per più canali:
   - lingua;
   - come lavora l'assistente;
   - permessi;
   - personalità e memorie;
   - rete;
   - sistema;
   - pagamenti;
   - i canali che non hanno una scheda.
3. **Un controllo per parametro.** Gli altri posti mostrano il valore in sola lettura, con un collegamento.
   Fanno eccezione solo le differenze vere del capitolo 4: conversazione aperta, altro dispositivo, prima che il server parta.
4. **Al massimo due livelli**: scheda e sottoscheda. Dentro una sottoscheda ci sono solo sezioni a fisarmonica, mai un'altra barra.
   La terza barra di Voce/Avatar sparisce, perché la voce diventa una scheda con le sue sottoschede, come Modelli.

Questa regola cambia il piano del 21 novembre, che voleva la scheda Voce «solo per provare». L'alternativa che lo mantiene è la domanda Q1 in `07_motivi_domande.md`.

## 5.2 Impostazioni: da 15 voci a 10

```mermaid
flowchart LR
  S[Impostazioni] --> G[Generale]
  S --> A[Assistente]
  S --> P[Permessi]
  S --> PE[Personalità]
  S --> M[Memorie]
  S --> W[Ricerca web]
  S --> C[Canali di messaggi]
  S --> R[Rete e accesso]
  S --> SY[Sistema]
  S --> WL[Portafoglio]

  G --> G1[Lingua dell'interfaccia]
  G --> G2[Dimensione dell'interfaccia]
  G --> G3[Configurazione guidata all'avvio]
  G --> G4[Cartelle delle conversazioni]

  A --> A1[Valori di partenza delle conversazioni<br/>ex Machine Default di inferenza]
  A --> A2[Analisi e ottimizzazione del prompt<br/>vedi Q2]
  A --> A3[Domande e suggerimenti]
  A --> A4[Controlli prima che una risposta finisca]
  A --> A5[Sessione tecnica: cosa la usa]
  A --> A6[Controllo della lingua]

  P --> P1[Livello per canale:<br/>Chat, Voce, Telegram,<br/>Riga di comando, Telefoni]
  P --> P2[Regole di permesso dei telefoni]
  P --> P3[App MCP: chiamate agli strumenti]

  PE --> PE1[Elenco e scheda della personalità<br/>con voce e avatar]
  PE --> PE2[Memoria della personalità]
  PE --> PE3[Importa da callAPIcall]

  M --> M1[Su di te: memorie, pesi,<br/>note fuori dal PC, esporta]
  M --> M2[Note di progetto e wiki]
  M --> M3[Lezioni]

  W --> W1[Servizi di ricerca e lettori]
  W --> W2[Motori personalizzati]
  W --> W3[Dark web]

  C --> C1[Telegram, vedi Q3]
  C --> C2[Riga di comando]

  R --> R1[Ascolto del server:<br/>indirizzo, porta, nomi, chiave]
  R --> R2[Accesso dai telefoni:<br/>Tailscale, ascolto, chiavi]
  R --> R3[Segreto per le modifiche]

  SY --> SY1[Memoria lasciata agli altri programmi]
  SY --> SY2[Lavori pesanti: immagini e video]
  SY --> SY3[Riavvia il server o il servizio voce]

  WL --> WL1[Carte, dati, accessi, pagamenti]
```

## 5.3 Le schede principali che cambiano

```mermaid
flowchart LR
  V[Voce e avatar] --> V1[Prova]
  V --> V2[Conversazione vocale]
  V --> V3[Avatar]
  V --> V4[Riunioni]
  V --> V5[Telefonate]
  V2 --> V2a[Chi risponde, personalità]
  V2 --> V2b[Frase di attivazione]
  V2 --> V2c[Tasti: voce e dettatura]
  V2 --> V2d[Archivi e uscita privata]
  V2 --> V2e[Lingua parlata e voci per lingua]
  V3 --> V3a[I tuoi avatar: crea, prepara, addestra]
  V3 --> V3b[Uscita, motori, accelerazione]
  V4 --> V4a[Entra, pianificazione, verbali, copilota]
  V4 --> V4b[Impostazioni delle riunioni e calendario]
  V5 --> V5a[Linea, approvazioni, risposta automatica]
  V5 --> V5b[Archivi per le telefonate, chiamate recenti]

  MO[Modelli] --> MO1[Providers]
  MO --> MO2[Uso]
  MO --> MO3[Qwen Loader]
  MO --> MO4[Convertitore]
  MO --> MO5[Altri motori]
  MO --> MO6[Servizi vocali]
  MO --> MO7[Benchmark]
  MO1 --> MO1a[Quale provider fa ogni funzione<br/>più analisi visiva]
  MO1 --> MO1b[Per rotta: capacità e ragionamento,<br/>motore locale compreso]
  MO3 --> MO3a[Modelli su questo PC:<br/>cartelle e modello predefinito]
  MO3 --> MO3b[Motore acceso o spento]
  MO6 --> MO6a[Tutti i modelli vocali,<br/>anche quelli di supporto, e la cartella]

  CX[Connettori] --> CX1[Skill]
  CX --> CX2[Server MCP]
  CX --> CX3[App MCP]
  CX --> CX4[Plugin]
  CX --> CX5[Mod]
  CX --> CX6[Importati]
  CX --> CX7[Fonti e ricerca online]
  CX7 --> CX7a[Fonti del catalogo, cartelle di skill,<br/>ricerca online, richieste dell'agente]

  KN[Conoscenza] --> KN1[Archivi]
  KN --> KN2[Impostazioni generali]
  CT[Contatti] --> CT1[Gruppi, contatti e numeri,<br/>tipi di permesso]
  PL[Piani] --> PL1[Filtro nel cloud degli eventi]
```

## 5.4 Lo stesso albero, in parole

**Impostazioni** (10 voci, nessuna sottobarra)
1. **Generale**: lingua dell'interfaccia, dimensione dell'interfaccia, configurazione guidata, cartelle delle conversazioni.
2. **Assistente**: valori di partenza delle conversazioni, analisi del prompt (se resta qui, Q2), domande e suggerimenti, controlli prima della fine, sessione tecnica, controllo della lingua.
3. **Permessi**: una tabella, una riga per canale; le regole dei telefoni; le app MCP.
4. **Personalità**: la scheda di ogni personalità, che è l'unico posto della sua voce e del suo avatar, la sua memoria e l'importazione da callAPIcall.
5. **Memorie**: su di te (con il permesso di mandare le note fuori), note di progetto e wiki, lezioni.
6. **Ricerca web**: com'è oggi.
7. **Canali di messaggi**: Telegram (Q3) e riga di comando, senza i loro livelli, che vanno in Permessi.
8. **Rete e accesso**: ascolto del server con l'unica porta, accesso dai telefoni, segreto per le modifiche.
9. **Sistema**: memoria lasciata agli altri programmi e file di paging, lavori pesanti con lo stato di immagini e video, riavvii.
10. **Portafoglio**: com'è oggi.

**Voce e avatar** (scheda principale, 5 sottoschede): Prova, Conversazione vocale, Avatar, Riunioni, Telefonate.

**Modelli** (7 sottoschede): le sei di oggi più Benchmark.
- Providers riceve la capacità e il ragionamento del motore locale e l'analisi visiva.
- Qwen Loader riceve le cartelle, il modello predefinito e l'interruttore del motore.
- Servizi vocali riceve i modelli di supporto.

**Connettori** (7 sottoschede): skill, server MCP, app MCP, plugin, mod, importati, fonti e ricerca online.
Tutto ciò che si installa, si accende o si spegne sta qui e solo qui.

**Conoscenza**: archivi e impostazioni generali. **Contatti**: anche i numeri della rubrica. **Piani**: anche il filtro nel cloud.

## 5.5 Telefono e schermi stretti (360, 390 e 1280 px)

- **Sotto i 600 px** le barre di sottoschede non scorrono di lato:
  - diventano un elenco a tutta larghezza, con una riga per sottoscheda;
  - un tocco apre la sottoscheda, che ha in cima «‹ Impostazioni» per tornare.
  Così 10 voci stanno in una schermata a 360×640.
- **Dentro una sottoscheda**:
  - le sezioni sono a fisarmonica, chiuse tranne la prima;
  - ogni intestazione è alta almeno 48 px;
  - le avanzate stanno in «Avanzate» chiuso.
- **La tabella dei permessi** sotto i 600 px diventa una scheda per canale (nome, livello, «cosa vuol dire»), non una tabella che scorre.
- **Sola lettura con collegamento**: il valore e «Cambia in…», come pulsante da 48 px, non come link minuscolo.
- **La ricerca nelle impostazioni** c'è già nella palette (`shell.js:81`, `settingsAt`). Va aggiornata a ogni spostamento, così chi conosce il vecchio nome trova il nuovo posto.
