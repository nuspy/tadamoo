# 3. I doppioni: parametro e ogni posto che lo imposta

Legenda:
- **[V] stesso parametro**: verificato nel codice, la stessa chiave o la stessa chiamata al server.
- **[P] probabile**: sembra lo stesso parametro, ma non l'ho provato fino in fondo.
- **[C] stesso concetto**: parametri diversi che la persona vive come la stessa cosa. Si trovano in posti diversi senza una regola visibile.

## 3.1 Stesso parametro in più posti

| # | Parametro | Dove si imposta oggi | Prova |
|---|---|---|---|
| D1 | Porta del server (`server.port`) | Modelli > Qwen Loader > Server; Impostazioni > Rete; finestra di avvio desktop **[P]** | `loader.js:40`, `network_api.py:31` **[V]** |
| D2 | Analisi del prompt (spento/regole/completo) | barra della Chat; Impostazioni > Inferenza; Android > Opzioni della conversazione | `promptswitch.js:2-3`, `server_prefs.dart:13` (`api/intake`) **[V]** |
| D3 | Ottimizza il prompt | barra della Chat; Impostazioni > Inferenza; Android > Opzioni | `optimize.js:2-3`, `server_prefs.dart` **[V]** |
| D4 | Accendi o spegni una skill, un plugin o un server MCP | Impostazioni > Modelli e capacità (albero); Connettori; Android > Capacità | `api/capabilities/settings` in `capabilities.js`, `connectors.js`, `capabilities_screen.dart:53` **[V]** |
| D5 | Richieste di installazione dell'agente | Impostazioni > Modelli e capacità; Android > Capacità | `api/capabilities/requests` **[V]** |
| D6 | Avatar e voce di una personalità | Impostazioni > Personalità (motore, voce, avatar); scheda Voce > Avatar > «Usalo» | `va.use.voice`: «La sua voce ora è…» **[V]** |
| D7 | Cartelle dei modelli | Impostazioni > Modelli e capacità; Qwen Loader alla prima volta; finestra desktop alla prima volta | `models.js:189`, `models.js:227` **[V]** |
| D8 | Scarica un modello | Impostazioni > Admin > Modelli; bottone «Scarica un modello» in Modelli | `adm.dl.help`: «Apre l'elenco in Models» **[V]** |
| D9 | Modello predefinito del server | Impostazioni > Modelli e capacità; finestra desktop «usa come predefinito» | **[P]** |
| D10 | VRAM da lasciare libera | Qwen Loader; finestra desktop | **[P]** |
| D11 | Profilo di caricamento | Qwen Loader; Providers (riga di un provider locale); finestra desktop | **[P]** |
| D12 | Chiave di Jev | Impostazioni > Cloud e privacy; Modelli > Providers (Jev è un provider) | `pl.set.key.unused` rimanda a Providers **[P]** |

## 3.2 Stesso concetto, parametri diversi, posti diversi

| # | Concetto | Posti | Nota |
|---|---|---|---|
| D13 | **Livello di permesso** | chip della Chat; Voce/Avatar > Comune; Voce/Avatar > Chat (Telegram); Generale > Riga di comando; Telefoni (modalità massima e regole); Android (modalità delle nuove conversazioni) | Sei posti per una sola domanda: «cosa può fare senza chiedere da questo canale?». Chat, voce e Telegram usano la stessa chiamata (`api/permission-level`) con un canale diverso. |
| D14 | **Ragionamento** | barra della Chat (conversazione); pannello di inferenza Machine Default; Loader `server.reasoning-effort`; Providers «Ragionamento» per provider | Quattro livelli uno sopra l'altro, e la pagina non dice quale vince. |
| D15 | **Lunghezza di una risposta** | Loader «lunghezza impostata a mano» (`api/loader/length`); Providers «lunghezza di risposta» per provider; pannello di inferenza `max_tokens` | I primi due sono la capacità dichiarata della rotta, il terzo è un tetto per richiesta. Per il motore locale la capacità sta nel Loader, per gli altri in Providers. |
| D16 | **Sessione tecnica** | Loader `server.side-slot` (lo spazio); Chat > Altro (sì o no per conversazione); Android > Opzioni; Inferenza > usi; nota in Domande e suggerimenti | La persona non sa dove si accende. |
| D17 | **Quale modello fa una funzione** | Providers > «quale provider usa ogni funzione»; Controllo della lingua (lingua → provider); Lavori pesanti (provider nel frattempo); Capacità > Analisi visiva; Consiglio (rotta per consigliere) | Cinque tabelle dello stesso tipo. |
| D18 | **Risposta che si ripete** | Loader: ripetizioni di passaggi e di ragionamento (motore); Inferenza: interrompi una risposta che si ripete (harness) | Due livelli con nomi quasi uguali. |
| D19 | **Visione** | Loader `server.vision`; Capacità > Analisi visiva | La seconda dice di accendere la prima nel Loader. |
| D20 | **Installare skill e connettori** | Impostazioni > Skill (`api/skills/install`); Connettori (`api/connectors/install`); Importati (`api/import`); `/install-skill` in chat | Tre strade e tre elenchi di ciò che è installato. |
| D21 | **App MCP** | Capacità > App MCP (dove si apre, chiamate agli strumenti); Connettori > App MCP (elenco) | |
| D22 | **Fonti di cose da installare** | Connettori > «Providers» (fonti del catalogo); Capacità > Cerca online (fonti, marketplace) | La parola «Providers» vuol dire anche i fornitori dei modelli. |
| D23 | **Rubrica** | Voce/Avatar > Telefono «la mia rubrica»; scheda Contatti | Già segnato come doppione nel piano del 21 novembre. |
| D24 | **Archivi di conoscenza per canale** | Voce/Avatar > Comune (voce); Voce/Avatar > Telefono (telefonate); uscita privata per le domande in Riunioni | L'uscita privata serve agli archivi, non solo alle riunioni. |
| D25 | **Modello di embedding** | Voce/Avatar > Voce > Modelli vocali («embedding per la ricerca nella conoscenza», servizio voce); Knowledge > Ricerca semantica | Stessa etichetta, due modelli. Chi usa il primo: **[I]**. |
| D26 | **Documenti di riferimento** | Memorie > documenti di riferimento (RAG e CAG, una cartella); scheda Conoscenza (archivi) | Due sistemi di documenti. Se il primo serve ancora: **[I]**. |
| D27 | **Dove ascolta il server** | Rete (`server.host`); Telefoni «Ascolta su» (`remote.json`) | Due ascolti diversi con la stessa etichetta. |
| D28 | **Chiavi di accesso** | Rete > chiave del server; Telefoni > chiavi per telefono; Riga di comando > chiave; Loader > segreto per le modifiche | Il segreto per le modifiche sta nel Loader, cioè fra i parametri del modello. |
| D29 | **Motore acceso o spento** | Admin > Basalt; Loader carica e scarica; Android > accensione del PC | |
| D30 | **«Machine Default»** | il profilo di caricamento (Loader, menu desktop «carica all'avvio»); il preset di inferenza (Generale) | Stesso nome per due cose diverse. |
| D31 | **Dimensione del testo** | Generale > dimensione dell'interfaccia; barra della Chat A−/A+ | Portata diversa: tutta l'app o la sola conversazione. |
| D32 | **Personalità per canale** | Voce/Avatar > Comune; barra della Chat; Android > Avatar; Riunioni (per evento); Consiglio | |
| D33 | **Lingua** | Generale (interfaccia); Android (interfaccia e riconoscimento); Voce/Avatar > Lingua parlata; Chat (lingua di lettura, nel browser); Personalità (lingua) | |
| D34 | **Scorciatoie da tastiera** | Voce/Avatar > Comune «tasti rapidi»; Voce/Avatar > Voce «scorciatoia della dettatura» | Due schede diverse per due tasti dello stesso tipo. |

## 3.3 Sezioni nel posto sbagliato (non doppioni)

- **Riassumi un testo** (Inferenza): è un'azione.
- **Benchmark**: è uno strumento di misura del modello caricato.
- **Admin**: riavvii e motore, cioè azioni.
- **VRAM prestata** e **Immagini e video** (Generale): righe di solo stato.
- **Impostazioni di inferenza: il Machine Default** sta in Generale, non in Inferenza.
- **Importa da callAPIcall** (Voce > Modelli vocali): crea personalità e voci clonate.
- **Cloud e privacy** contiene solo il filtro del planner.
- **Parametri di caricamento** (Modelli e capacità): solo un bottone verso il Loader.

## 3.4 Totale

- 12 parametri in più posti, di cui 8 verificati e 4 probabili.
- 22 concetti sparsi su parametri diversi.
- 8 sezioni fuori posto.
