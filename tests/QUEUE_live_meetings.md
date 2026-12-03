# Coda dei test con riunioni reali

**Stato: tutti IN ATTESA. Nessuna riunione vera è stata aperta, nessun browser è stato avviato verso una riunione, nessun audio è stato catturato.**
Vanno eseguiti solo dopo l'autorizzazione esplicita dell'utente, di giorno, in una riunione di prova creata da lui con almeno un'altra persona (o un secondo account).

## Prima di cominciare (a cura dell'utente)

- Playwright con il suo Chromium installati (`pip install playwright`, `python -m playwright install chromium`); il servizio vocale acceso con l'STT caricato.
- In Impostazioni > Voce > Riunioni: «Per conto di chi» compilato. Per la voce: un cavo audio virtuale installato (per esempio VB-CABLE), il suo lato di ingresso scelto come microfono della riunione.
- Il registro da guardare dopo ogni prova: `meetings-audit.jsonl` accanto a `voice.json`.

## Test in coda

| # | Cosa si fa | Cosa si verifica | Stato |
|---|---|---|---|
| 1 | Ingresso come ospite in una Meet di prova (spunta del diritto, parola spenta) | l'annuncio compare nella chat in inglese e italiano; la sala d'attesa e l'ammissione funzionano; il registro ha `join` e `announced` | in attesa del via |
| 2 | Dopo l'ingresso, un partecipante scrive «stop» nella chat | il bot esce subito, scrive l'addio, non resta nessuna cartella di riunione, il registro ha `objection` | in attesa del via |
| 3 | Un partecipante dice «stop» a voce | come il 2, e le parole dette prima non compaiono da nessuna parte | in attesa del via |
| 4 | L'organizzatore rimuove il bot durante la finestra, poi dopo il consenso | in entrambi i casi esce e cancella; il registro ha `removed` | in attesa del via |
| 5 | Nessuna obiezione per tutta la finestra, poi premi Esci | la cartella nasce solo dopo la finestra; c'è la trascrizione; il verbale si scrive; «Cancella» toglie tutto | in attesa del via |
| 6 | Modo «esplicito»: prima nessun «ok», poi un «ok» | senza «ok» esce al doppio della finestra e cancella; con «ok» resta | in attesa del via |
| 7 | Qualcuno entra a riunione iniziata | arriva un annuncio breve nella chat | in attesa del via |
| 8 | Gli stessi test 1, 2 e 5 su Teams e su Zoom | i selettori delle due piattaforme (ingresso, chat, uscita, partecipanti) reggono; se no si correggono in `adapters/` | in attesa del via |
| 9 | Parola accesa con il cavo virtuale; senza cavo | con il cavo: annuncio a voce, risposte solo se chiamato per nome, mai sopra un altro; senza: il messaggio «no virtual microphone found...» e nessuna voce | in attesa del via |
| 10 | Avatar caricato con la camera virtuale accesa, scelta come camera della riunione, e «Mostra l'avatar come camera» acceso | il bot entra con camera e microfono spenti; dopo il consenso la camera si accende e si vede l'avatar; il microfono si accende solo mentre parla | in attesa del via |
| 11 | Copilota (Maiusc+F4) durante una chiamata, con la condivisione dello schermo accesa | la finestra dei suggerimenti non compare nella condivisione; si vede solo da te; «Rispondi con audio» passa dal cavo | in attesa del via |
| 12 | Calendario con una tua app OAuth (Google, poi Microsoft) e un evento spuntato | l'ingresso un minuto prima, con lo stesso annuncio e consenso; i token stanno solo nel gestore credenziali | in attesa del via |
| 13 | Linux (PulseAudio, v4l2loopback), se mai | cattura dal monitor e voce nel microfono virtuale; scritto, non provato | in attesa del via |
| 14 | Colloquio di prova su Teams con l'intervistatore vocale e il copilota aperto (sotto) | tutto quello che elenca la pagina di revisione | in attesa del via |

## Test 14: il copilota in un colloquio vero su Teams

Lo script `tests/live/copilot_interview.py` fa da intervistatore: entra come ospite in un suo Chromium, parla con la sintesi vocale del servizio
(messa nella pagina come microfono, quindi senza cavo virtuale), ti sente dal tuo microfono, giudica le risposte e ti contesta errori e
contraddizioni. Registra cosa sente e suggerisce il copilota (`/copilot/thread`), fa i controlli automatici, fa giudicare ogni suggerimento
a un modello e alla fine apre la pagina di revisione (nella cartella `D:/tmp/copilot_live_<data>`). Non accende e non cambia nulla di TaDaMoo.

Prima (a cura tua):
- server TaDaMoo acceso con un modello per il cervello diretto, servizio voce con STT e TTS caricati;
- Playwright per Python nella `.venv` (`.venv/Scripts/python.exe -m pip install playwright`, e se serve `-m playwright install chromium`);
- cuffie o auricolari come uscita predefinita e come altoparlante di Teams: senza, il tuo microfono sente anche l'intervistatore;
- in Voce e avatar > Riunioni: «Copilota: su questa chiamata» con il ruolo del colloquio, «senti anche le mie risposte» acceso,
  «Rispondi con audio» spento; se vuoi, un archivio con il tuo CV tra quelli del copilota;
- una riunione Teams creata da te (per esempio «Riunione immediata»), a cui partecipi con il tuo account.

Avvio: `.venv/Scripts/python.exe tests/live/copilot_interview.py --url "<link della riunione>" --role "<lo stesso ruolo>"`
(`--mic <parte del nome>` se il microfono non è quello predefinito; `--turns 8` domande principali).

Durante:
- stai zitto 2 secondi all'inizio (misura del rumore), poi ammetti l'intervistatore dalla sala d'attesa e apri il copilota (Maiusc+F4);
- rispondi a voce normalmente; sbaglia apposta almeno due risposte tecniche e contraddici una volta una cosa detta prima;
- quando l'intervistatore lo chiede, condividi tutto lo schermo con la finestra del copilota aperta, poi smetti;
- prova A-/A+ e -/+ nella finestra del copilota.

Cosa controlla da solo: copilota pronto, finestra esclusa dalla cattura (affinità riletta e cattura del PC), finestra assente da quello che
Teams trasmette, ogni frase dell'intervistatore arrivata al copilota e con quanti secondi di ritardo, numero di risposte, le tue risposte nel
filo come tue e mai come dell'altra parte, ogni risposta sbagliata seguita da una contestazione. Cosa giudichi tu (con il voto del modello
accanto): adatte al ruolo, coerenti con le tue risposte precedenti, correggono i tuoi errori, contestazioni giuste, comandi della finestra, archivi.
Non coperto: «Rispondi con audio» (in questa prova il tuo microfono in Teams è quello vero, non il cavo).
