# 9A. Righe: Generale, Assistente (ex Inferenza), Sistema

Colonne: # | Elemento (id o funzione, file) | Etichetta | Rotta | Posto nuovo | Azione

## Generale

| # | Elemento | Etichetta | Rotta | Posto nuovo | Azione |
|---|---|---|---|---|---|
| A1 | `st-lang` (`index.html:1188`, `settings.js`) | `st.lang.label` | browser e `tadamoo:lang` | Impostazioni > Generale > Lingua dell'interfaccia | Rinomina `st.lang.title` in «Lingua dell'interfaccia» |
| A2 | `st-ui-scale` (`index.html:1201`) | `ui.scale` | browser | Impostazioni > Generale > Dimensione dell'interfaccia | Resta |
| A3 | `st-wizard` (`settings.js:78`) | `st.wizard` | browser `tadamoo.wizard.skip` | Impostazioni > Generale > Avvio | Sposta fuori da `st-prefs`, in una sezione propria |
| A4 | `sb-path-chat` (`sessionsbase.js` `mount`) | `sb.kind.chat`, `sb.new` | `api/sessions-base/check`, `api/sessions-base/move` | Impostazioni > Generale > Dove si tengono le conversazioni | Resta |
| A5 | `sb-path-agent` (`sessionsbase.js` `mount`) | `sb.kind.agent`, `sb.new` | come A4 | come A4 | Resta |

## Assistente (`data-sub="assistant"`; etichetta `sub.inference` da «Inferenza» a «Assistente»)

**Valori di partenza delle conversazioni.** La sezione `inf-section` (`infdefault.js`) apre il pannello `chatset.js` legato al preset `Machine Default`.

| # | Elemento | Etichetta | Rotta | Posto nuovo | Azione |
|---|---|---|---|---|---|
| A6 | `inf-section`, `inf-open`, `inf-host` | `inf.title`, `inf.open` | `api/profiles` | Impostazioni > Assistente > Valori di partenza delle conversazioni | Sposta da Generale. Rinomina `inf.title` (risposta 9). Il nome salvato del preset resta `Machine Default`. |
| A7-A23 | i 17 campi `chatset.js` `FIELDS` (`{ key: …, id: "cs-…" }`), per esempio `cs-max_tokens` | `cs.*` di ogni campo | `api/profiles` | dentro A6 | Spostano con A6. Il pannello è lo stesso della Chat: nessun campo cambia. |

**Controlli prima che una risposta finisca** (sezione `gt-section`, `gate.js` `draw()`, rotta `api/gate`)

| # | Elemento | Etichetta | Rotta | Posto nuovo | Azione |
|---|---|---|---|---|---|
| A24 | `gt-commands` | `gt.commands` | `api/gate` (`verify_commands`) | Impostazioni > Assistente > Controlli prima che una risposta finisca | Sposta da Generale |
| A25 | `gt-mode` | `gt.mode` | `api/gate` (`verify_gate`) | come A24 | Sposta |
| A26 | `gt-rounds` | `gt.rounds` | `api/gate` (`verify_rounds`) | come A24 | Sposta |
| A27 | `gt-grace` | `gt.grace` | `api/gate` (`budget_grace`) | come A24 | Sposta |
| A28 | `gt-class` | `gt.class` | `api/gate` (`error_classifier`) | come A24 | Sposta |
| A29 | `gt-note-<tipo>` (uno per tipo) | `gt.note.<tipo>` | `api/gate` (`chat_notes`) | come A24 | Sposta |

**Analisi del prompt e Ottimizza il prompt** (risposta 2)

| # | Elemento | Etichetta | Rotta | Posto nuovo | Azione |
|---|---|---|---|---|---|
| A30 | `ps-set` (`index.html:1292`, `promptswitch.js`) | `ps.title`, `ps.off`, `ps.rules`, `ps.full` | `api/intake` (`intake`) | Impostazioni > Assistente > Analisi del prompt | **Sola lettura** «Cambia nella barra della Chat». Il controllo resta `ps-chat`. |
| A31 | `po-set` (`index.html:1294`, `optimize.js`) | `po.title` | `api/intake` (`optimize_prompt`) | come A30 | **Sola lettura**. Il controllo resta `po-chat`. |

**Domande e suggerimenti** (sezione `iq-section`, `intake.js`)

| # | Elemento | Etichetta | Rotta | Posto nuovo | Azione |
|---|---|---|---|---|---|
| A32 | `iq-chips` | `iq.sugg.on` | `api/intake` (`suggestions`) | Impostazioni > Assistente > Domande e suggerimenti | Sposta con la sezione |
| A33 | `iq-retry` | `iq.retry.on` | `api/intake` (`empty_retry`) | come A32 | Sposta |
| A34 | `iq-watch` e i campi `iq-loop_*` | `iq.loop.on` | `api/intake` (`loop_watch`, `loop_first`, `loop_step`, `loop_unit`, `loop_repeats`) | come A32 | Sposta |
| A35 | `iq-size` | `iq.size` | `api/intake` (`side_call_tokens`) | come A32 | Sposta |
| A36 | `iq-side` (nota) | `iq.side.on`, `iq.side.off` | – | come A32 | Sposta (è una nota) |

**Sessione tecnica: cosa la usa** (sezione `su-section`, `sideuses.js`)

| # | Elemento | Etichetta | Rotta | Posto nuovo | Azione |
|---|---|---|---|---|---|
| A37 | `su-open` e la finestra con `su-on-<uso>`, `su-prompt-<uso>` | `su.open`, `su.on`, `su.prompt` | `api/side-uses` | Impostazioni > Assistente > Sessione tecnica | Sposta |
| A38 | `su-route`, `su-route-consent` | `su.route.local`, `su.route.cloud` | `api/llm/assign` e `api/llm/consent` (`function: "technical"`) | come A37 | **[P] doppione** della riga «technical» della tabella delle funzioni in Modelli > Providers (B30). Se è la stessa: **Sola lettura** «Cambia in Providers». Da verificare nel passo 2. |
| A39 | `su-setup-type`, `su-setup-model`, `su-setup-url`, `su-setup-window`, `su-setup-go` | `su.setup.*` | `api/llm/technical` | come A37 | Sposta |

**Controllo della lingua** (sezione `lk-section`)

| # | Elemento | Etichetta | Rotta | Posto nuovo | Azione |
|---|---|---|---|---|---|
| A40 | `lk-lang`, `lk-prov`, `lk-model`, `lk-add`, elenco `lk-list` (`index.html:1317-1322`, `langcheck.js`) | `lk.language`, `lk.provider`, `lk.model`, `lk.add` | `api/language-check` | Impostazioni > Assistente > Controllo della lingua | Sposta |
| A41 | `lk-auto` | `lk.auto` | `api/language-check/offer` | come A40 | Sposta |

**Riassumi un testo** (sezione `sl-section`, risposta 6)

| # | Elemento | Etichetta | Rotta | Posto nuovo | Azione |
|---|---|---|---|---|---|
| A42 | `sl-text`, `sl-file`, `sl-level`, `sl-lang`, `sl-go`, `sl-copy`, `sl-save` (`summarylevels.js`) | `sm.title`, `sm.level`, `sm.lang`, `sm.go` | `api/summarize` | Impostazioni > Assistente > Riassumi un testo | Resta nella stessa sezione, che passa con la voce. Si decide più avanti (risposta 6). |

## Sistema (`data-sub="system"`, nuova voce)

| # | Elemento | Etichetta | Rotta | Posto nuovo | Azione |
|---|---|---|---|---|---|
| A43 | `st-share` (`settings.js:50`) | `st.share` | `api/prefs` | Impostazioni > Sistema > Memoria lasciata agli altri programmi | Sposta da Generale (`st-prefs`) |
| A44 | `st-pfmax` (`settings.js:68`) | `st.pfmax` | `api/prefs` (`commit_counts_page_file_max`) | come A43 | Sposta |
| A45 | `hv-mode-<livello>` (`heavyjobs.js`) | `hv.level`, `hv.mode.*` | `api/heavy/settings` (`mode`) | Impostazioni > Sistema > Lavori pesanti | Sposta da Generale |
| A46 | `hv-provider` | `hv.provider` | `api/heavy/settings` (`provider`) | come A45 | Sposta |
| A47 | `md-root` (`media.js`, stato) | `md.title` | `api/media` | dentro A45 | Sposta come riga di stato. La sezione `md-section` si toglie. |
| A48 | `vq-line` (`vrambroker.js`, stato) | `vq.title` | `api/vram/leases` | Monitor > VRAM Explorer | Sposta. La sezione `vq-section` esce da Impostazioni. |
| A49 | `admin.js`, blocco riavvio del server | `adm.title`, `adm.restart.help` | `api/admin/restart` | Impostazioni > Sistema > Riavvii | Sposta |
| A50 | `admin.js`, blocco riavvio del servizio voce | `adm.voice.title` | `api/admin/voice-service/restart` | come A49 | Sposta |

Le righe A7-A23 sono 17 campi in una riga sola, quindi questo file conta **50 righe**.
