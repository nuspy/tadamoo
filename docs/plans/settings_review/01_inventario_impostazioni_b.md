# 1B. Inventario di Impostazioni: Memorie, Personalità, Ricerca web, Voce/Avatar, Benchmark, Admin, Portafoglio

## Memorie (3 sezioni)

1. **Memorie** (`memories.js`), cioè quello che l'assistente sa della persona:
   - per la memoria a lungo e a breve termine: impara da ciò che scrivo, usa nelle risposte;
   - peso di ogni sezione;
   - **modelli che non sono su questo PC**: permetti o smetti di mandare le note fuori (`cloud_ok`), con due passi di conferma;
   - note: cerca, aggiungi, modifica, cancella;
   - cosa è stato imparato di recente;
   - schede delle conversazioni passate;
   - esporta in Markdown.
2. **Note di progetto, wiki e documenti di riferimento** (`knowledge.js`):
   - note aggiunte a una richiesta: punteggio minimo, massimo di note, massimo di token;
   - wiki (wikibridge): indirizzo, progetto, offrila a Chat e Agente;
   - **documenti di riferimento (RAG e CAG)**: cartella, modo d'uso.
3. **Lezioni dai compiti precedenti** (`lessons.js`): elenco per progetto, modifica, fissa, cancella, promuovi in AGENTS.md, aggiungi.

## Personalità (1 sezione)

**Personalità** (`personas.js`):
- elenco, nuova personalità, colleghi già pronti;
- scheda della personalità:
  - nome e lingua;
  - **motore della voce** e **voce**;
  - **avatar**;
  - prompt di sistema, carattere, profilo;
- memoria della personalità: note, impara dalle conversazioni, dimentica.

## Ricerca web (1 sezione)

**Ricerca web** (`websearch.js`, `darkwebset.js`):
- una scheda per servizio: usa per cercare, usa come lettore di pagine, chiave cloud, installazione su questo PC;
- motori personalizzati (nome, indirizzo con `{query}`);
- lettore delle pagine che rifiutano lo scaricamento;
- **dark web**:
  - Tor (installa, avvia, ferma);
  - archivi di leak;
  - siti onion propri;
  - browser usato quando serve.

## Voce/Avatar (4 sezioni, 6 schede interne)

La barra interna (`voicesubtabs.js:10-17`) mostra e nasconde quattro sezioni e quattro pannelli:

| Scheda | Cosa mostra |
|---|---|
| Comune | il pannello comune di `vb-section` |
| Voce | il pannello voce di `vb-section`, più tutta `vo-section` («Modelli vocali») |
| Telefono | `vph-section` |
| Avatar | il pannello avatar di `vb-section` |
| Riunioni | il pannello riunioni di `vb-section` |
| Chat | `tgm-section` (Telegram) |

Sopra tutte le schede resta lo stesso titolo «Voce/Avatar». Il contenuto di ognuna è questo:

**Comune** (`voicetab.js:174-178`):
- chi risponde: diretto o agente;
- personalità della voce;
- **livello di permesso della voce**;
- tasti rapidi;
- avvio automatico con la frase (`voicewake.js`): frase, azione, solo la mia voce, sensibilità, chiudi dopo i secondi di silenzio, registrazioni, addestramento;
- **archivi di conoscenza per la voce**.

**Voce**:
- quando parli sopra l'avatar (`voiceinterrupt.js`): rimanda alla sessione tecnica in Inferenza;
- lingua parlata (`voicelanguage.js`): segui la mia lingua, lingue ammesse, **voce di ogni lingua**, soglia, frase breve;
- dettatura (`voicedictation.js`): interruttore e scorciatoia;
- **modelli vocali** (`voice.js`): un riquadro per diarizzazione, rilevamento voce, **embedding per la ricerca nella conoscenza** e frase di attivazione, ognuno con modello, dispositivo e memoria;
- cartella dei modelli vocali;
- **importa da callAPIcall** (personalità e voci clonate).

**Telefono** (`telephony.js`):
- linea telefonica;
- approvazione delle chiamate avviate dall'agente;
- approva senza chiedere solo la mia rubrica;
- frase iniziale «sono un'IA»;
- l'IA risponde alle chiamate in arrivo;
- il mio telefono chiama tramite il PC;
- nome per conto di chi chiama;
- chi compone sul telefono Android e indirizzo adb;
- **la mia rubrica (un numero per riga)**;
- prefissi a tariffa speciale;
- **archivi di conoscenza per le telefonate**;
- chiamate in attesa e ultime chiamate (stato dal vivo).

**Avatar**:
- uscita dell'avatar: camera virtuale (`voiceavatar.js` settingsCard);
- motori dell'avatar (`voiceengines.js`): motore, altezza dell'immagine, prepara (`voicesetup.js`);
- accelerazione dell'avatar (`voiceenhance.js`): limiti, costo per fotogramma.

**Riunioni** (`voicemeet.js` settingsCard):
- per conto di chi, nome nella riunione, microfono virtuale, altro nome a cui risponde;
- parla per impostazione, camera dell'avatar, può parlare senza essere chiamato;
- entra da solo nelle riunioni pianificate;
- copilota: risposte suggerite, audio, nascondi dalla condivisione;
- consenti ai programmi di far entrare il bot;
- **uscita privata per le domande**. La usano gli archivi che chiedono a voce, quindi non solo le riunioni.

**Chat** (`telegram.js`):
- token del bot, prova;
- ascolta Telegram;
- **livello di permessi di Telegram**;
- persone ammesse, mittenti ignorati;
- canale principale, messaggio di prova;
- importa da Hermes.

## Benchmark (1 sezione)

**Benchmark** (`bench.js`): modello e macchina, limite di potenza della GPU, importa, controlla, avvia una prova.
**È uno strumento di misura, non un'impostazione.**

## Admin (1 sezione)

**Admin** (`admin.js`):
- riavvia il server;
- riavvia il servizio voce;
- **Modelli**: apre l'elenco dei download in Modelli. Lo stesso fa il bottone «Scarica un modello» in Modelli;
- **Basalt (il motore)**: spegni o accendi il motore.

## Portafoglio (vista propria)

**Portafoglio** (`wallet.js`):
- carte, dati personali, accessi, segreti nel deposito;
- sistemi di pagamento e limiti;
- pagamenti automatici, con tre finestre di conferma.

## Conteggio

In Impostazioni ci sono 15 voci, 35 sezioni (più la vista Portafoglio) e 6 schede interne. Le singole impostazioni sono circa **250**, così contate:
- ogni controllo che salva un valore conta 1;
- un elenco modificabile conta 1;
- le righe di solo stato e le azioni non contano.

È un conto a mano sul codice (**stima**, ±15%): Generale circa 37 (17 nel pannello di inferenza), Ricerca web circa 28, Memorie circa 23, Inferenza circa 23, Voce/Avatar circa 72 nelle sei schede, Portafoglio circa 17, il resto fra 1 e 14 per voce.
