# Coda dei test con chiamate telefoniche reali

**Nessuna chiamata reale è stata fatta.** Le voci 1-4 sono `tests/test_live_calls.py` (da sole girano contro un servizio callAPIcall finto che non compone nulla; con le variabili qui sotto
vanno al servizio vero), la 5 è `tests/queuecheck/test_gpu_agent.py::test_calls_5_...` (modello vero, servizio finto, in `QUEUE_GPU=1`), le 6-10 sono `voice/tests/test_queue_calls.py`
(servizio vocale vero, instradatore che non compone).

## Cosa resta, e perché

| Cosa | Perché non si può automatizzare |
|---|---|
| Una chiamata vera dal modem GSM e una dal telefono Android (APK `android/dialer`, audio Bluetooth), compresa la risposta in arrivo con il numero di prova che chiama | serve l'hardware (modem, telefono, SIM) e squilla un telefono vero; la politica, la frase che dichiara l'IA e il registro sono già provati con l'instradatore finto |

## Come si eseguono le prove con la linea vera (solo dopo il via esplicito dell'utente)

```powershell
$env:TADAMOO_LIVE_CALLS = "1"                 # senza questa variabile i test girano contro il servizio finto
$env:TADAMOO_LIVE_CALL_NUMBER = "+39..."      # numero di prova scelto dall'utente
$env:TADAMOO_VOICE_TOKEN = "<token del servizio vocale, voice-service.token>"
python -m pytest tests/test_live_calls.py -v -p no:cacheprovider
```

## Regole

- Un solo numero, scelto dall'utente; mai numeri di terzi o di servizi pubblici.
- Mai di notte e mai in orari che disturbino chi risponde.
- Ogni chiamata dichiara di essere un assistente IA (art. 50 AI Act). I test controllano la frase prima di comporre.
- Niente tentativi automatici dopo un timeout: si guarda prima lo stato della chiamata.
- Tutto ciò che non richiede una linea vera (contratto del client, permessi, rifiuto dell'approvazione) è già coperto da `tests/test_integration_contracts.py` con un servizio finto.
