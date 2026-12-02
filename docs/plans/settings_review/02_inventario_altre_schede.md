# 2. Inventario fuori da Impostazioni: le altre schede, la barra della Chat, Android e desktop

Qui c'è solo quello che imposta qualcosa o ripete una voce di Impostazioni.

## Modelli (sei schede interne, `index.html:1115-1121`)

**Providers** (`providers.js`):
- modello primario;
- **quale provider usa ogni funzione**;
- altri programmi tramite le API OpenAI e Anthropic;
- **Consiglio**: consiglieri con personalità, compito, rotta, giri, tetto di chiamate, moderatore;
- per ogni provider:
  - tipo, nome, indirizzo, chiave;
  - **profilo di caricamento**;
  - finestra di contesto e output massimo;
  - **lunghezza di risposta**;
  - **ragionamento**;
  - token al giorno;
  - scarica da solo quando non serve;
  - consenso ai dati personali.

**Uso**: token per provider e per periodo. Solo lettura.

**Qwen Loader** (`loader.js:8-60`). I campi sono divisi in gruppi:
- VRAM da lasciare libera;
- contesto e cache KV;
- velocità;
- memoria;
- cache delle conversazioni;
- avanzate;
- **Server**:
  - **`server.port`**;
  - **`server.vision`**;
  - **`server.reasoning-effort`**;
  - ripetizioni di passaggi;
  - **`server.side-slot`**, cioè la sessione tecnica.

Nella stessa pagina ci sono anche:
- profili di caricamento: usa, salva, rinomina, elimina, predefinito, esporta, importa;
- «Ripristina Machine Default»;
- configurazione guidata;
- **lunghezza di una risposta impostata a mano** (`loader.js:362`, `api/loader/length`);
- **segreto per le modifiche fatte tramite questo server** (`cs.*`);
- avvia solo server;
- la prima volta, le **cartelle dei modelli** (`models.js:189`).

**Convertitore**: converte, prova, confronta. È uno strumento.

**llama.cpp** (e le schede degli altri motori, `engines.js`): programma, avvio, arresto, aggiornamento.

**Servizi vocali** (`voiceload.js`): per riconoscimento, sintesi e avatar:
- abilita;
- modello, dispositivo, memoria;
- quando si carica;
- minuti di inattività;
- Avvia, Ferma, Riavvia.

## Voce (scheda principale, `voicetab.js`)

Il commento in cima dice «nulla da impostare qui». Dentro però ci sono:
- **Provalo**, **Ultimo scambio**, **Servizio** (stato e collegamento a Servizi vocali): uso e stato;
- **Avatar** (`voiceavatar.js` mount):
  - elenco degli avatar, crea, prepara il video, elimina;
  - **«Usalo» con una personalità, che cambia l'avatar e la voce della personalità**;
  - addestramento di un modello personalizzato (`voicetrain.js`);
- **Riunioni** (`voicemeet.js` mount):
  - entra ora, esci;
  - pianificazione (`voiceplan.js`), con personalità e camera per riunione;
  - **collega il calendario** (OAuth);
  - verbali, copilota.

## Connettori (`connectors.js`)

Schede interne:
- skill;
- server MCP;
- app MCP;
- plugin;
- mod;
- **«Providers»**. Qui sono le fonti del catalogo dei connettori (repository GitHub, cartelle di skill), non i provider dei modelli.

In ogni scheda si vede cosa è installato e cosa si può installare, con installa, disinstalla, aggiorna, configura, account e token GitHub.
**Accendere e spegnere** usa la stessa chiamata di Impostazioni > Modelli e capacità (`api/capabilities/settings`, in `connectors.js` e in `capabilities.js`).

## Conoscenza (scheda principale, `rag.js`)

Progetti, archivi, documenti, fonti, prova una domanda.
Le impostazioni generali stanno invece in Impostazioni > Knowledge.

## Contatti (scheda principale, `contacts.js`)

Gruppi e contatti, tipi di permesso, categorie.
È la rubrica delle telefonate, ma Impostazioni > Voce/Avatar > Telefono ha **una sua rubrica** (un numero per riga).

## Barra della Chat (`index.html:505-560`)

Sono controlli della conversazione aperta, tranne due:
- modalità (con strumenti, solo domanda, solo modello);
- ruolo, personalità, consiglio;
- ragionamento e token di ragionamento;
- «Impostazioni», cioè il pannello di inferenza della conversazione;
- dimensione del testo e larghezza della conversazione;
- sotto «Altro»:
  - sessione tecnica sì o no;
  - lavora fino in fondo;
  - privata, dimentica;
  - trasferisci su Telegram;
- chip del livello di permesso (Maiusc+Tab, `agentchat.js:1407`): il livello della Chat;
- **analisi del prompt** e **ottimizza il prompt**: un valore unico per tutto il PC, lo stesso di Impostazioni > Inferenza (`promptswitch.js:2-3`);
- microfono e leggi le risposte (`chatvoice.js`): la lingua di lettura è salvata nel browser; la voce è quella predefinita del servizio (`tts/test` senza voce).

## Monitor > Sicurezza (`netwatch.js`)

Interruttore, cosa è coperto, processi osservati, impostazioni, registro, eccezioni.

## App Android (`mobile/lib/src`)

**Impostazioni** (`settings_screen.dart`):
- indirizzo del server, chiave, scansione del codice, Tailscale;
- lingua, lingua del riconoscimento;
- **voce** del telefono;
- leggi ad alta voce le risposte;
- **modalità delle nuove conversazioni**;
- posizione.

Pagine collegate:
- **Avatar** (`avatar_settings.dart`):
  - chi risponde di solito;
  - personalità;
  - motore, risoluzione, qualità;
  - dove va il suono, full duplex.
- **Capacità** (`capabilities_screen.dart`): accendi e spegni, richieste di installazione. Le stesse chiamate di Impostazioni > Modelli e capacità.
- **Opzioni della conversazione** (`server_prefs.dart`):
  - **analisi del prompt**, **ottimizza il prompt**, **sessione tecnica**: scrive `api/intake`, come la pagina web;
  - lavora fino in fondo (`api/persistence`);
  - consiglio, immagini e grafici, ruolo.
- **Impostazioni di inferenza** per conversazione e profili (`inference_settings_screen.dart`).
- Skill personali, autenticatore, accensione del PC.

## App desktop C# (`tools/windows/desktop`)

**Finestra di avvio**, prima che il server parta:
- modello e profilo di caricamento;
- **VRAM da lasciare libera**;
- **porta**;
- cartelle dei modelli;
- **usa come modello predefinito del server**.

**Menu dell'icona**:
- server;
- ricarica con altri parametri;
- avvia solo server;
- **carica il Machine Default all'avvio**;
- spegni.

## Riferimenti scritti che puntano al posto sbagliato

Questi testi nominano posti che non ci sono più:
- `vl.noengine` (`index.html:1110`): «Impostazioni > Providers». Providers è in Modelli.
- `vm.off.behalf`, `vm.cal.autojoin.off`, `va.q.fallback`: «Impostazioni > Voce > Riunioni». Oggi è Voce/Avatar > Riunioni.
- `voicesetup.js:2`, `voicedl.js:3`, `voice.js:2`: «Settings > Voice».

Ogni spostamento proposto deve aggiornare questi rimandi. Si trovano con una ricerca di «Impostazioni >» e «Settings >» in `i18n.js` e nei commenti.
