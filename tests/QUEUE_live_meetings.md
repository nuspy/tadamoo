# Coda dei test con riunioni reali

**Stato: nessuna riunione vera è stata aperta, nessun browser è stato avviato verso una riunione, nessun audio è stato catturato.**
Le voci 1-10 e 12 sono ora automatiche: `voice/tests/test_queue_meetings.py` (sessione e adattatori veri di Meet, Teams e Zoom su una pagina finta, riconoscimento vocale e audio finti). Restano qui solo le voci che richiedono una riunione o una macchina vera, e vanno eseguite solo dopo l'autorizzazione esplicita dell'utente, di giorno, in una riunione di prova creata da lui con almeno un'altra persona (o un secondo account). I selettori veri delle tre piattaforme non si possono provare senza entrare in una riunione vera.

## Prima di cominciare (a cura dell'utente)

- Playwright con il suo Chromium installati (`pip install playwright`, `python -m playwright install chromium`); il servizio vocale acceso con l'STT caricato.
- In Impostazioni > Voce > Riunioni: «Per conto di chi» compilato. Per la voce: un cavo audio virtuale installato (per esempio VB-CABLE), il suo lato di ingresso scelto come microfono della riunione.
- Il registro da guardare dopo ogni prova: `meetings-audit.jsonl` accanto a `voice.json`.

## Test in coda (non automatizzabili senza una riunione o una macchina vera)

| # | Cosa si fa | Cosa si verifica | Perché resta |
|---|---|---|---|
| 11 | Copilota (Maiusc+F4) durante una chiamata, con la condivisione dello schermo accesa | la finestra dei suggerimenti non compare nella condivisione; si vede solo da te; «Rispondi con audio» passa dal cavo | serve una vera condivisione dello schermo in una chiamata vera e un cavo audio vero |
| 13 | Linux (PulseAudio, v4l2loopback), se mai | cattura dal monitor e voce nel microfono virtuale; scritto, non provato | serve una macchina Linux con PulseAudio e v4l2loopback; non c'è |
| 14 | Colloquio di prova su Teams con l'intervistatore vocale e il copilota aperto (sotto) | tutto quello che elenca la pagina di revisione | entra in una riunione Teams vera con la voce e il microfono dell'utente; lo script è già pronto e fa da solo i controlli |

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
