# 4. Le differenze d'uso reali: quando più di un posto è giusto

La regola dell'utente:
- un controllo che imposta lo stesso parametro sta in un posto solo;
- più posti si giustificano solo con una differenza d'uso vera, cioè un altro canale, un altro dispositivo o un'altra portata.

Qui sotto, per ogni gruppo, cosa resta separato, perché, e cosa si unisce.

## 4.1 La scelta della voce (l'esempio dell'utente)

Oggi una voce si sceglie in quattro modi diversi:

| Chi parla | Dove si sceglie oggi | Differenza vera? |
|---|---|---|
| L'assistente nella conversazione a voce, l'avatar, il copilota | Personalità (motore e voce); scheda Voce > Avatar > «Usalo» | **No**: è lo stesso campo della personalità (D6). |
| La stessa voce quando cambia lingua | Voce/Avatar > Voce > Lingua parlata > «Voce di ogni lingua» | **Sì**: è un altro parametro, globale, che vale solo per i motori con più voci per lingua. |
| Il lettore delle risposte nella Chat | barra della Chat: solo la lingua, nel browser; voce predefinita del servizio | **Sì**: dipende dal browser e legge il testo della Chat, non parla con una personalità. |
| L'app Android | Android > Impostazioni > Voce (sintesi del telefono) | **Sì**: altro dispositivo, altra sintesi. |
| Il motore di sintesi caricato | Modelli > Servizi vocali | **Sì**: dice cosa gira, non chi parla. |

**Proposta:**
- La voce dell'assistente si sceglie solo in **Personalità**.
- La scheda Avatar mostra quale personalità usa l'avatar, con un collegamento alla personalità, ma senza un controllo.
- «Voce di ogni lingua» resta con la lingua parlata, perché agisce quando la lingua cambia.
- Il lettore della Chat resta nella Chat.

Oggi il lettore della Chat non ha una scelta della voce. Aggiungerla sarebbe una funzione nuova: è la domanda Q7.

## 4.2 Il livello di permesso

Ogni canale ha il suo livello, e sono parametri diversi: Chat, voce, Telegram, riga di comando, telefoni.
Quindi più valori sono giusti. Non è giusto che stiano in cinque pagine diverse, ognuna con un suo aspetto.

**Proposta: una pagina «Permessi»**, con una riga per canale e lo stesso controllo a quattro livelli.

Due restano fuori, perché sono una differenza vera:
- il **chip della Chat** cambia la conversazione aperta, non il valore di partenza. È contesto d'uso;
- la **modalità delle nuove conversazioni** sull'app Android è la scelta del telefono, dentro il massimo che il PC concede. Il massimo resta nella pagina Permessi.

## 4.3 La personalità per canale

Ogni canale ha la sua personalità di partenza: voce, Chat, riunioni, consiglio, avatar del telefono. Sono valori diversi, quindi la differenza è vera.

**Proposta:**
- ogni canale tiene la sua scelta nella propria pagina;
- la barra della Chat sceglie per la conversazione aperta;
- la pianificazione delle riunioni sceglie per la singola riunione.

## 4.4 Ragionamento e lunghezza della risposta

Qui ci sono due cose diverse.
- **Per richiesta** (cosa chiede questa conversazione):
  - livello di ragionamento e tetto di token nella barra e nel pannello di inferenza della conversazione;
  - il valore di partenza nel Machine Default.
  - È una differenza vera: conversazione contro valore di partenza.
- **Per rotta** (cosa sa fare quel modello):
  - capacità dichiarata e ragionamento di una rotta. Oggi il motore locale sta nel Loader, gli altri in Providers.
  - **Non è** una differenza vera: è la stessa colonna, con una riga in più.

**Proposta:**
- la capacità e il ragionamento di ogni rotta, motore locale compreso, solo in **Modelli > Providers**;
- il Loader tiene solo come si carica il motore.

Se `server.reasoning-effort` del Loader serve ancora ai programmi esterni che non dicono niente, è la domanda Q5.

## 4.5 La finestra desktop e la prima volta nel Loader

**Differenza vera.** Prima che il server parta, la pagina web non esiste. La finestra desktop deve quindi chiedere modello, profilo, VRAM libera, porta e cartelle.
Lo stesso vale per il Loader la prima volta, quando mancano le cartelle.

**Proposta:**
- restano;
- scrivono gli stessi valori del posto unico nella pagina web;
- usano le stesse etichette.

Che la porta e la VRAM della finestra desktop scrivano proprio la stessa configurazione è **[P]**, da verificare prima di toccarle.

## 4.6 L'app Android

**Differenza vera di dispositivo.** Il telefono non ha la pagina web, quindi capacità, analisi del prompt, ottimizza e sessione tecnica sono gli stessi valori mostrati sul telefono.

**Proposta:**
- restano;
- portano gli stessi nomi e lo stesso raggruppamento della pagina web, in modo che la persona li riconosca.

Le impostazioni del solo telefono restano sue: indirizzo, chiave, lingua, voce, posizione, avatar del telefono.

## 4.7 Archivi di conoscenza per canale

**Differenza vera.** Nella voce risponde solo alla persona. Nella telefonata c'è una terza persona, e un archivio può chiedere prima.

**Proposta:**
- ogni canale tiene la sua scelta;
- l'«uscita privata per le domande» va accanto agli archivi della voce, perché è lì che si usa.

## 4.8 Dimensione del testo e lingua

**Differenza vera di portata:**
- dimensione dell'interfaccia (tutta l'app) contro dimensione della conversazione (A−/A+);
- lingua dell'interfaccia, lingua parlata dall'avatar, lingua della personalità, lingua di lettura della Chat.

**Proposta:** restano separate. Le etichette dicono la portata, per esempio «Lingua dell'interfaccia» invece di «Lingua».

## 4.9 Chiavi e ascolto

**Differenza vera:**
- chiave del server, chiavi dei telefoni, chiave della riga di comando e segreto per le modifiche sono accessi diversi;
- l'ascolto del server e quello dei telefoni sono due ascolti diversi.

**Proposta:** tutti insieme in **Rete e accesso**, ognuno con il suo nome:
- «Ascolto del server»;
- «Ascolto per i telefoni».

## 4.10 Dove una differenza non c'è

| Parametro | Posto unico proposto |
|---|---|
| Porta del server (D1) | Rete e accesso. Il Loader la mostra in sola lettura. |
| Analisi del prompt e ottimizza (D2, D3) | vedi Q2: barra della Chat **oppure** Impostazioni, non tutte e due. |
| Accendi e spegni capacità, richieste, installazioni, app MCP, fonti (D4, D5, D20-D22) | scheda Connettori |
| Cartelle dei modelli, modello predefinito (D7, D9) | scheda Modelli |
| Scarica un modello (D8) | il bottone in Modelli (si toglie da Admin) |
| Avatar e voce della personalità (D6) | Personalità |
| Rubrica (D23) | scheda Contatti |
| Quale modello fa una funzione (D17) | Modelli > Providers > «Quale provider usa ogni funzione», con una riga in più per l'analisi visiva. Restano con la loro funzione il controllo della lingua (un elenco per lingua, in Assistente) e il provider dei lavori pesanti (in Sistema), perché ognuno è legato all'interruttore della sua funzione. |
| Motore acceso o spento (D29) | Modelli > Qwen Loader (si toglie da Admin) |
