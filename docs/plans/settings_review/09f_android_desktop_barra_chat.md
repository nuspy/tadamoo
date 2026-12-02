# 9F. Righe: barra della Chat, app Android, app desktop

Colonne: # | Elemento (id o funzione, file) | Etichetta | Rotta | Posto nuovo | Azione

## Barra della Chat (`index.html:505-560`)

Le righe C1-C3 (livello, chip, regole dei comandi), C32 (Telegram) ed E81 (microfono e lettore) stanno nei file 9C e 9E.

| # | Elemento | Etichetta | Rotta | Posto nuovo | Azione |
|---|---|---|---|---|---|
| F1 | `ps-chat` (`promptswitch.js`) | `ps.title`, `ps.off`, `ps.rules`, `ps.full` | `api/intake` (`intake`) | Barra della Chat | **Resta**: è il controllo unico (risposta 2). Togliere `data-label` o adattarlo, se la sola lettura in Assistente lo richiede. |
| F2 | `po-chat` (`optimize.js`) | `po.title` | `api/intake` (`optimize_prompt`) | Barra della Chat | **Resta**: controllo unico (risposta 2) |
| F3 | `chatmode` | `ch.mode`, `ch.mode.*` | conversazione | Barra della Chat | Resta |
| F4 | `coderole` | `cd.role` | conversazione | Barra della Chat | Resta |
| F5 | `persona` | `pe.label` | conversazione | Barra della Chat | Resta: personalità della conversazione aperta (4.3) |
| F6 | `council-on` | `co.label` | conversazione | Barra della Chat | Resta |
| F7 | `effort` | testo fisso «Thinking» | conversazione | Barra della Chat | Resta (4.4) |
| F8 | `effort-budget` | `cs.budget.short` | conversazione | Barra della Chat | Resta |
| F9 | `cs-open` e il pannello `chatset` | `cs.open` | `api/agent/sessions/<id>/inference` | Barra della Chat | Resta. È lo stesso pannello di A6, legato alla conversazione. |
| F10 | `vs-font-down`, `vs-font-up`, `vs-width-down`, `vs-width-up` | `vs.group` | browser | Barra della Chat | Resta (4.8) |
| F11 | `tech-toggle` (`technical.js`) | `tech.tip` | `api/technical-session` | Barra della Chat > Altro | Resta: vale per la conversazione |
| F12 | `wud-toggle` (`persistence.js`) | `wud.tip` | `api/persistence` | Barra della Chat > Altro | Resta |
| F13 | `priv-toggle`, `forget-open` (`privacy.js`) | `priv.*` | `api/agent/sessions/<id>/…` | Barra della Chat > Altro | Resta |

## App Android (`mobile/lib/src`)

| # | Elemento | Etichetta | Rotta | Posto nuovo | Azione |
|---|---|---|---|---|---|
| F14 | `settings_screen.dart`: indirizzo, chiave, scansione, Tailscale | `set.address`, `set.key`, `set.scan`, `set.tailscale` | – (sul telefono) | Android > Impostazioni | Resta |
| F15 | lingua e lingua del riconoscimento | `set.language`, `set.speechlocale` | – | come F14 | Resta |
| F16 | voce del telefono | `set.voice` | – | come F14 | Resta (4.1) |
| F17 | leggi ad alta voce le risposte | `set.autospeak` | – | come F14 | Resta |
| F18 | modalità delle nuove conversazioni | `set.mode` | conversazione | come F14 | Resta. Il massimo si sceglie in Impostazioni > Permessi > Telefoni (C8). Il testo d'aiuto, se nomina «Impostazioni > Telefoni», va aggiornato. |
| F19 | posizione | `set.place` | – | come F14 | Resta |
| F20 | `avatar_settings.dart`: chi risponde, personalità, motore, risoluzione, qualità, dove va il suono, full duplex | `av.brain`, `avatar.persona`, `av.engine`, `av.res`, `av.q`, `av.route`, `av.duplex` | – (avatar del telefono) | Android > Avatar | Resta |
| F21 | `capabilities_screen.dart`: accendi e spegni, richieste | `cap.title`, `cap.sub` | `api/capabilities`, `/settings`, `/requests/approve`, `/requests/reject` | Android > Connettori | **Rinomina** `cap.title` in «Connettori», come sul web |
| F22 | `server_prefs.dart`: analisi del prompt, ottimizza, sessione tecnica | `ps.title`, `po.title`, `side.title` | `api/intake` | Android > Opzioni della conversazione | Resta: stesso valore, altro dispositivo (4.6). I nomi seguono la barra della Chat. |
| F23 | `server_prefs.dart`: lavora fino in fondo, consiglio, immagini e grafici, ruolo | `wud.title`, `council.title`, `vis.title`, `role.title` | `api/persistence`, `api/intake` | come F22 | Resta |
| F24 | `inference_settings_screen.dart`: inferenza per conversazione e profili | – | `api/inference/component/session/…`, `api/inference/profiles` | Android > Impostazioni di inferenza | Resta. Se mostra «Machine Default» per il preset di inferenza, va rinominato come A6 (risposta 9). |
| F25 | skill personali, autenticatore, accensione del PC | `psk.title`, `authn.title`, `pc.title` | le loro rotte | Android | Resta |

## App desktop C# (`tools/windows/desktop/MainForm.cs`)

| # | Elemento | Etichetta | Rotta | Posto nuovo | Azione |
|---|---|---|---|---|---|
| F26 | finestra di avvio: modello, profilo di caricamento, VRAM da lasciare libera, porta, cartelle, «Usa come modello predefinito» (`MainForm.cs:161-185`, `227-296`, `376`) | `Tr.T("Modello", …)`, `Tr.T("Porta", …)` e simili | riga di comando e configurazione, prima che il server parta | Desktop | **Resta** (4.5). Da verificare che la porta e la VRAM scrivano la stessa configurazione di C12 e del Loader **[P]**. |
| F27 | menu dell'icona «Carica il Machine Default all'avvio» (`MainForm.cs:104`) | `Tr.T("Carica il Machine Default all'avvio", …)` | configurazione | Desktop | **Resta** con lo stesso nome (risposta 9) |

Questo file conta **27 righe**.
