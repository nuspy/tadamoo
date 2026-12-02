# 9E. Righe: la voce (Impostazioni > Voce/Avatar, scheda Voce, Servizi vocali)

Colonne: # | Elemento (id o funzione, file) | Etichetta | Rotta | Posto nuovo | Azione

«svc» vuol dire `api/voice/service/call`, cioè la rotta che inoltra al servizio vocale, seguita dal percorso inoltrato.

## Voce e avatar > Prova (oggi nella scheda Voce, `voicetab.js` `build()`)

| # | Elemento | Etichetta | Rotta | Posto nuovo | Azione |
|---|---|---|---|---|---|
| E1 | `vt-hold` | `vt.talk.hold` | svc `/session/start`, `/session/stop` | Voce e avatar > Prova | Sposta nella sottoscheda |
| E2 | `vt-say`, `vt-say-go` | `vt.say.label`, `vt.say.button` | svc `/brain/say` | come E1 | Sposta |
| E3 | `vt-stop` | `vt.talk.stop` | svc `/session/stop` | come E1 | Sposta |
| E4 | `vt-voice-go` e il menu dei contatti | `vt.voice.confirm.button` | svc `/brain/voice/confirm`, `api/contacts` | come E1 | Sposta |
| E5 | `vt-card-last` (stato) | `vt.last` | svc `/brain/state` | come E1 | Sposta |
| E6 | `vt-card-service`, `vt-open-models` | `vt.service`, `vt.fn.open` | svc `/functions` | come E1 | Sposta |
| E7 | `vt-open-chat` (risposta in attesa) | `vt.pending.open` | – | come E1 | Sposta |

## Voce e avatar > Conversazione vocale

Oggi stanno nei pannelli `vbs-panel-common` e `vbs-panel-voice` di `voicetab.js` `paintSettings()`.

| # | Elemento | Etichetta | Rotta | Posto nuovo | Azione |
|---|---|---|---|---|---|
| E8 | `vb-mode-<modo>` (`modePick`) | `vt.mode.legend`, `vt.mode.*` | `api/voice/brain` (`mode`) | Voce e avatar > Conversazione vocale > Chi risponde | Sposta |
| E9 | `vb-persona` (`personaPick`) | `vt.persona` | `api/voice/brain` (`persona`) | come E8 | Sposta |
| E10 | `vb-hotkeys` (`hotkeys`) | `vt.hotkeys` | `api/voice/brain` (`hotkeys`) | Voce e avatar > Conversazione vocale > Tasti | Sposta, insieme a E30 |
| E11 | `vb-archives` (`archivesPick`) | `va.brain.label` | `api/voice/brain` (`archives`) | Voce e avatar > Conversazione vocale > Archivi e uscita privata | Sposta |
| E12 | `vw-phrase` (`voicewake.js`) | `vw.phrase` | `api/voice/wake` | Voce e avatar > Conversazione vocale > Frase di attivazione | Sposta |
| E13 | `vw-action` | `vw.action` | `api/voice/wake` | come E12 | Sposta |
| E14 | `vw-owner` | `vw.owner` | `api/voice/wake` | come E12 | Sposta |
| E15 | `vw-generic` | `vw.generic` | `api/voice/wake` | come E12 | Sposta |
| E16 | `vw-sens` | `vw.sens` | `api/voice/wake` | come E12 | Sposta |
| E17 | `vw-idle` | `vw.idle` | `api/voice/wake` | come E12 | Sposta |
| E18 | registrazioni della frase e della casa, cancella | `vw.rec.pos`, `vw.rec.neg`, `vw.clear` | svc (registrazione), `api/voice/wake` | come E12 | Sposta |
| E19 | `vw-job`, Addestra | `vw.train` | `api/voice/wake` | come E12 | Sposta |
| E20 | «Non l'ho detto» | `vw.false` | `api/voice/wake` | come E12 | Sposta |
| E21 | `vi-enabled` (`voiceinterrupt.js`) | `vi.title` | `api/voice/interruptions` | Voce e avatar > Conversazione vocale > Interruzioni | Sposta. Il rimando `vi.session` dice «Impostazioni > Inferenza»: diventa «Impostazioni > Assistente». |
| E22 | `vi-offer` | `vi.*` | `api/voice/interruptions` | come E21 | Sposta |
| E23 | `vlg-follow` (`voicelanguage.js`) | `vlg.follow` | `api/voice/language` (`follow`) | Voce e avatar > Conversazione vocale > Lingua parlata | Sposta |
| E24 | `vlg-lang-<codice>` | `vlg.enabled` | `api/voice/language` (`enabled`) | come E23 | Sposta |
| E25 | voce di ogni lingua e ascolto di prova | `vlg.voices`, `vlg.voice`, `vlg.voices.play` | `api/voice/language` (`voices`), `api/voice/models` | come E23 | Sposta. Resta qui, non in Personalità (4.1). |
| E26 | `vlg-threshold` | `vlg.threshold` | `api/voice/language` (`threshold`) | come E23 | Sposta |
| E27 | `vlg-short` | `vlg.short` | `api/voice/language` (`short_s`) | come E23 | Sposta |
| E28 | Torna all'automatico | `vlg.auto` | `api/voice/language` | come E23 | Sposta |
| E29 | `vd-enabled` (`voicedictation.js`) | `vd.enabled` | `api/voice/dictation` | Voce e avatar > Conversazione vocale > Tasti | Sposta |
| E30 | `vd-hotkey` | `vd.hotkey` | `api/voice/dictation` | come E29 | Sposta |
| E31 | `vm-set-private_output` (`voicemeet.js` `settingsCard`) | `vm.set.private` | `api/voice/meetings` (`private_output`) | Voce e avatar > Conversazione vocale > Archivi e uscita privata | Sposta da Riunioni (D24). Aggiornare il rimando `va.q.fallback`. |
| E32 | domande di consenso degli archivi (`voicearchives.js`, finestra) | `va.q.title` | `api/voice/consent`, `api/voice/consent/answer` | Resta: si apre su ogni pagina | Resta |
| E79 | **Voce predefinita del lettore delle risposte della Chat** | da creare, per esempio `cv.voice` | da creare. Oggi `chatvoice.js` `synth()` chiama `tts/test` senza voce. | Voce e avatar > Conversazione vocale > Lettore della Chat | **Nuovo** (risposta 7). Il posto è una mia proposta. |

## Impostazioni > Personalità (da Voce/Avatar > Voce)

| # | Elemento | Etichetta | Rotta | Posto nuovo | Azione |
|---|---|---|---|---|---|
| E33 | `vo-im-source`, `vo-im` e Importa (`voice.js`) | `vo.im.title`, `vo.im.source`, `vo.im.run` | `api/voice/import/plan`, `api/voice/import/run` | Impostazioni > Personalità > Importa da callAPIcall | Sposta |

## Modelli > Servizi vocali (da Voce/Avatar > Voce > Modelli vocali)

| # | Elemento | Etichetta | Rotta | Posto nuovo | Azione |
|---|---|---|---|---|---|
| E34 | `vo-model-<svc>` per diarizzazione, rilevamento voce, embedding, frase | `vo.svc.*`, `vo.model` | `api/voice/select` | Modelli > Servizi vocali, sotto STT, TTS e avatar | Sposta. Per l'embedding nessuna rimozione prima della fine di Code Mode (risposta 4). |
| E35 | `vo-device-<svc>` | `vo.device` | `api/voice/placement` | come E34 | Sposta |
| E36 | `vo-memory-<svc>` | `vo.memory` | `api/voice/placement` | come E34 | Sposta |
| E37 | download dei modelli di supporto (`voicedl.js`, `ids: [diarization, vad, embedding, wake]`) | `vo.dl.button` | `api/voice/download…` | come E34 | Sposta, unendo gli `ids` a quelli di `voiceload.js` |
| E38 | `vo-dir` | `vo.dir.label` | `api/voice/models-dir` | come E34 | Sposta |

**Restano in Servizi vocali** (`voiceload.js`), come oggi:

| # | Elemento | Etichetta | Rotta | Posto nuovo | Azione |
|---|---|---|---|---|---|
| E82 | `vl-on-<svc>` | `vl.load` | `api/voice/enabled` | Modelli > Servizi vocali | Resta |
| E83 | `vl-model-<svc>` | `vl.model` | `api/voice/select` | come E82 | Resta |
| E84 | `vl-device-<svc>`, `vl-memory-<svc>` | `vo.device`, `vo.memory` | `api/voice/placement` | come E82 | Resta |
| E85 | `vl-load-<svc>`, `vl-idle-<svc>` | `vl.when`, `vl.idle` | `api/voice/load-mode` | come E82 | Resta |
| E86 | Avvia, Ferma, Riavvia; «Cambia servizi in memoria» (`vl-reload`) | `vl.apply.*`, `vl.reload` | `api/voice/functions/plan`, `/apply`, `/stop`, `/reload-llm` | come E82 | Resta |

## Voce e avatar > Telefonate (da Voce/Avatar > Telefono, `telephony.js`)

Tutti i campi salvano con `api/voice/telephony`.

| # | Elemento | Etichetta | Rotta | Posto nuovo | Azione |
|---|---|---|---|---|---|
| E40 | linea telefonica | `vo.tel.transport` | `api/voice/telephony` | Voce e avatar > Telefonate > Linea | Sposta |
| E41 | chi compone sul telefono Android | `vo.tel.control` | come E40 | come E40 | Sposta |
| E42 | `vo-tel-adb` | `vo.tel.adb` | come E40 | come E40 | Sposta |
| E43 | chiamate avviate dall'agente o da un programma | `vo.tel.approval` | come E40 | Voce e avatar > Telefonate > Approvazioni | Sposta (resta fuori da Permessi, risposta 8) |
| E44 | approva senza chiedere solo la mia rubrica | `vo.tel.contacts.only` | come E40 | come E43 | Sposta |
| E45 | frase iniziale «sono un'IA» | `vo.tel.disclosure` | come E40 | come E43 | Sposta |
| E46 | l'IA risponde alle chiamate in arrivo | `vo.tel.answer` | come E40 | come E43 | Sposta |
| E47 | il mio telefono chiama tramite questo PC | `vo.tel.phone` | come E40 | come E43 | Sposta |
| E48 | `vo-tel-behalf` | `vo.tel.behalf` | come E40 | come E40 | Sposta |
| E49 | `vo-tel-contacts` (un numero per riga) | `vo.tel.contacts` | come E40 (`contacts`) | Contatti | **Togli** (D23), dopo aver portato ogni numero in Contatti (`api/contacts/items`). Altrimenti i numeri si perdono. Chi legge `contacts` dal lato server (la regola di E44) deve leggere i Contatti: è codice da cambiare, non solo pagina. |
| E50 | `vo-tel-premium` | `vo.tel.premium` | come E40 | come E43 | Sposta |
| E51 | `vo-tel-archives` | `va.calls.label` | come E40 (`archives`) | Voce e avatar > Telefonate > Archivi | Sposta |
| E52 | chiamate in attesa: Approva, Rifiuta | `vo.tel.approve`, `vo.tel.deny` | svc | Voce e avatar > Telefonate | Sposta |
| E53 | ultime chiamate e riconoscimento della voce | `vo.tel.recent`, `vo.tel.voice.pick` | svc, `api/contacts` (`contact_id`) | come E52 | Sposta |
| E54 | Salva | `vo.tel.save` | come E40 | come E40 | Sposta |

## Voce e avatar > Avatar

| # | Elemento | Etichetta | Rotta | Posto nuovo | Azione |
|---|---|---|---|---|---|
| E55 | `va-camera` (`voiceavatar.js` `settingsCard`) | `va.cam.label` | `api/voice/avatar` (`virtual_camera`) | Voce e avatar > Avatar > Uscita | Sposta |
| E56 | `ve-<dispositivo>-<motore>` (`voiceengines.js`) | `ve.title` | `api/voice/avatar/engines/select` | Voce e avatar > Avatar > Motori | Sposta |
| E57 | `ve-res-<dispositivo>` | `ve.res` | come E56 | come E56 | Sposta |
| E58 | `ve-set-<dispositivo>`, pannello Prepara (`voicesetup.js`: Python, installa, controlla) | `vse.title`, `vse.python`, `vse.install`, `vse.check` | `api/voice/download…`, svc | come E56 | Sposta |
| E59 | `ae-sdk` (`voiceenhance.js`) | `ae.title` | `api/voice/avatar` (`enhance`) | Voce e avatar > Avatar > Accelerazione | Sposta |
| E60 | `ae-fpscap` | `ae.limits` | come E59 | come E59 | Sposta |
| E61 | `ae-hcap` | `ae.limits` | come E59 | come E59 | Sposta |
| E62 | `ae-<gruppo>-<nome>` (altre opzioni) | `ae.*` | come E59 | come E59 | Sposta |
| E63 | elenco degli avatar: Carica, `va-say`, Prepara, Elimina (`voiceavatar.js` `mount`) | `va.list`, `va.load`, `va.prepare`, `va.delete` | `api/voice/avatar/…`, svc | Voce e avatar > Avatar > I tuoi avatar | Sposta dalla scheda Voce |
| E64 | `va-use-<slug>`, «Usalo» con una personalità | `va.use.pick`, `va.use.go` | `api/personas/<slug>/update` | – | **Togli** (D6). Al suo posto: il nome della personalità e «Apri la personalità». |
| E65 | nuovo avatar: `va-new`, `va-file-*`, `va-name`, bocca | `va.new`, `va.name.label`, `va.make.go` | `api/voice/avatar/wizard/…` | come E63 | Sposta |
| E66 | addestramento (`voicetrain.js`, `vtr-*`) | `vtr.*` | `api/voice/avatar/…`, `api/voice/download…` | come E63 | Sposta |

## Voce e avatar > Riunioni

**Impostazioni delle riunioni** (`voicemeet.js` `settingsCard`, `api/voice/meetings`)

| # | Elemento | Etichetta | Rotta | Posto nuovo | Azione |
|---|---|---|---|---|---|
| E67 | `vm-set-on_behalf_of` | `vm.set.behalf` | `api/voice/meetings` | Voce e avatar > Riunioni > Impostazioni delle riunioni | Sposta |
| E68 | `vm-set-allow_programs_join` | `vm.set.programs` | come E67 | come E67 | Sposta (fuori da Permessi, risposta 8) |
| E69 | `vm-set-display_name` | `vm.set.name` | come E67 | come E67 | Sposta |
| E70 | `vm-set-virtual_mic` | `vm.set.mic` | come E67 | come E67 | Sposta |
| E71 | `vm-set-wake_phrase` | `vm.set.wake` | come E67 | come E67 | Sposta |
| E72 | `vm-set-speak` | `vm.set.speak` | come E67 | come E67 | Sposta |
| E73 | `vm-set-camera` | `vm.set.camera` | come E67 | come E67 | Sposta |
| E74 | `vm-set-proactive` | `vm.set.proactive` | come E67 | come E67 | Sposta |
| E75 | `vm-set-autojoin` | `vm.set.autojoin` | come E67 | come E67 | Sposta |
| E76 | `vm-set-copilot_replies`, `vm-set-copilot_audio_reply`, `vm-set-copilot_hide_from_capture` | `vm.set.replies`, `vm.set.audio`, `vm.set.hide` | come E67 | come E67 | Sposta |
| E77 | `vm-set-consent_mode`, `vm-set-consent_window_s` | `vm.mode`, `vm.window` | come E67 | come E67 | Sposta |
| E87 | `vm-set-archives`, `vm-set-copilot_archives` | `va.meet.label`, `va.cop.label` | come E67 | come E67 | Sposta |

**Riunioni dal vivo** (oggi nella scheda Voce, `voicemeet.js` `mount`)

| # | Elemento | Etichetta | Rotta | Posto nuovo | Azione |
|---|---|---|---|---|---|
| E78 | entra (`vm-url`, `vm-rights`, `vm-speak`, `vm-mode`, `vm-window`), esci, verbali, copilota, pianificazione (`voiceplan.js`, `vp-*`) | `vm.join.title`, `vm.join`, `vm.leave`, `vm.past.open`, `vm.cop.open` | `api/voice/meetings`, svc | Voce e avatar > Riunioni | Sposta dalla scheda Voce |
| E80 | collega e scollega il calendario | `vm.cal.connect`, `vm.cal.disconnect` | `api/voice/meetings`, svc | Voce e avatar > Riunioni > Impostazioni delle riunioni, accanto a E75 | Sposta |

## Barra della Chat (lettore e microfono)

| # | Elemento | Etichetta | Rotta | Posto nuovo | Azione |
|---|---|---|---|---|---|
| E81 | `vc-lang`, `vc-speak`, `vc-send` (`chatvoice.js:93`) | `vc.*` | browser `tadamoo.chatvoice` | Barra della Chat | **Resta**: dipende dal browser (4.1) |

Questo file conta **86 righe**. Il numero E39 non è usato; E79-E87 stanno nelle sezioni dove servono.
