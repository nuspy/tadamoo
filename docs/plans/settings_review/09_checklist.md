# 9. Checklist di attuazione

È la lista da controllare dopo ogni passo, per essere sicuri che nessuna impostazione vada persa.
- Segue le risposte dell'utente in `08_risposte.md`.
- Ha una riga per ogni impostazione o controllo dell'inventario (file 01 e 02).
- Scritta il 2 dicembre 2026 sul codice di master.

## File

| File | Contenuto | Righe della checklist |
|---|---|---|
| `09_checklist.md` | questo indice, la legenda, i contenitori da creare | – |
| `09a_generale_assistente_sistema.md` | Generale, Inferenza diventata Assistente, Sistema | 50 |
| `09b_modelli_connettori_conoscenza.md` | Modelli e capacità, Skill, Knowledge, Cloud e privacy, Benchmark, Admin, Loader, Providers, Connettori | 54 |
| `09c_permessi_rete_canali.md` | livelli di permesso, Telefoni, Rete, Telegram, Riga di comando | 37 |
| `09d_memorie_personalita_web_portafoglio.md` | Memorie, Personalità, Ricerca web, Portafoglio | 61 |
| `09e_voce.md` | Voce/Avatar (6 schede), scheda Voce, Servizi vocali, lettore della Chat | 86 |
| `09f_android_desktop_barra_chat.md` | barra della Chat, app Android, app desktop | 27 |
| `09g_test_e_rimandi.md` | stringhe dei test statici che cambiano, palette, rimandi in `i18n.js` | – |

**In tutto 315 righe.** Ogni campo conta come una riga, anche dove una riga della tabella ne raccoglie più di uno: per esempio A7-A23 sono i 17 campi del pannello di inferenza.

## Legenda delle colonne

- **Elemento**: l'id nel DOM, oppure la funzione e il file che lo costruisce oggi.
  - Un id che finisce con `-` ha un suffisso: il servizio, la chiave, il canale.
  - `index.html:N` indica un controllo scritto nella pagina.
- **Etichetta**: la chiave i18n del testo che la persona vede.
- **Rotta**: la chiamata al server. «browser» vuol dire che il valore sta in `localStorage`.
- **Posto nuovo**: scheda > sottoscheda > sezione.
- **Azione**:
  - **Sposta**: lo stesso controllo, nel posto nuovo, con la stessa rotta;
  - **Sola lettura**: il controllo resta solo come valore, con il pulsante «Cambia in…» verso il posto unico;
  - **Togli**: è un doppione; l'impostazione resta nel posto unico indicato;
  - **Rinomina**: cambia solo l'etichetta, mai la chiave salvata;
  - **Resta**: nessun cambiamento;
  - **Nuovo**: un controllo che non esiste ancora (risposta 7).

**Regola per non perdere niente:**
- nessuna rotta e nessun nome di campo salvato cambia;
- si spostano i nodi e i titoli, non i dati;
- il preset di inferenza rinominato tiene il nome salvato `Machine Default` in `presets.json` (`chatset.js` `MACHINE`): cambia solo il testo mostrato (risposta 9).

## Le schede principali dopo il cambiamento

Chat, Agentic coding, Azioni richieste, Piani, Cron, Monitor, Modelli, Connettori, Conoscenza, **Voce e avatar** (era Voce), Contatti, **Canali di messaggi** (nuova), Canary, Task, Impostazioni.

Impostazioni scende a **9 voci**: Generale, Assistente, Permessi, Personalità, Memorie, Ricerca web, Rete e accesso, Sistema, Portafoglio.

## I contenitori da creare, e cosa entra in ognuno

**1. Scheda principale «Voce e avatar»** (`view-voice`, `tab-voice`; etichetta `tab.voice` da «Voce» a «Voce e avatar»)
- Le sue sottoschede usano la barra `viewsub` di `subtabs.js`, aggiungendo il gruppo `voice` a `GROUPS`. `voicesubtabs.js` e la barra `vbs-tabs` si tolgono.
- **Prova**: le schede di `voicetab.js` `build()` `talk`, `last`, `service`.
- **Conversazione vocale**:
  - il pannello `vbs-panel-common` di `voicetab.js` `paintSettings()`, senza `permission()`, con `VoiceWake.settingsCard` e `archivesPick()`;
  - il pannello `vbs-panel-voice`: `VoiceInterrupt`, `VoiceLanguage`, `VoiceDictation`;
  - il campo `vm-set-private_output`, preso da `VoiceMeet.settingsCard`;
  - il nuovo «Lettore delle risposte della Chat» (riga E79).
- **Avatar**:
  - `VoiceAvatar.mount` (elenco, crea, prepara, addestra, `voicetrain.js`), oggi nella scheda Voce;
  - il pannello `vbs-panel-avatar`: `VoiceAvatar.settingsCard`, `VoiceEngines.settingsCard`, `VoiceEnhance.settingsCard`.
- **Riunioni**:
  - `VoiceMeet.mount` (entra, pianificazione `voiceplan.js`, verbali, copilota, calendario), oggi nella scheda Voce;
  - il pannello `vbs-panel-meetings` (`VoiceMeet.settingsCard`), senza l'uscita privata.
- **Telefonate**: la sezione `vph-section` (`telephony.js`), senza la rubrica, che va in Contatti, e senza nessun livello.

Escono da Impostazioni le sezioni `vb-section`, `vo-section`, `vph-section` e `tgm-section`, e la voce `voice` di `GROUPS.settings`.

**2. Scheda principale «Canali di messaggi»** (nuova: `tab-channels`, `view-channels`; risposta 3)
- **Telegram**: la sezione `tgm-section` (`telegram.js`), senza `tgm-level`.
- **Riga di comando**: la sezione `tm-section` (`terminal.js`), senza `tm-mode`.
  - È una mia scelta: dopo la risposta 3 la riga di comando non ha più un posto ovvio. L'alternativa è Impostazioni > Generale.
- WhatsApp e Viber, quando ci saranno, avranno qui una sottoscheda ciascuno.

**3. Impostazioni > Permessi** (nuova sezione `pm-section`, `data-sub="permissions"`, nuovo script)
- Una riga per canale, con le stesse rotte di oggi:
  - Chat: il controllo del livello predefinito di `agentchat.js` (`api/permission-level`, canale `chat`), se esiste fuori dal chip; da verificare nel passo 3;
  - Voce: `voicetab.js` `permission()`;
  - Telegram: `tgm-level`;
  - Riga di comando: `tm-mode`;
  - Telefoni: `mb-chooses`, `mb-maxmode`, `mb-rules`.
- App MCP: `capabilities.js`, la scelta `tool_calls` (`ma.set.calls`).

**4. Impostazioni > Assistente** (`data-sub="assistant"`, al posto di `inference`)
- Le sezioni `ps-section` (solo in lettura), `iq-section`, `su-section`, `lk-section` e `sl-section` (risposta 6).
- Da Generale: `inf-section` e `gt-section`.

**5. Impostazioni > Sistema** (`data-sub="system"`)
- Da Generale: `hv-section` (con dentro la riga di `md-section`) e `st-prefs`, solo i campi `st-share` e `st-pfmax`.
- Da Admin: `adm-section` senza il blocco Modelli e senza il blocco Motore.

**6. Impostazioni > Rete e accesso** (`data-sub="network"`, etichetta `sub.network` da «Rete» a «Rete e accesso»)
- `nw-section` (`network.js`);
- `mb-section` (`mobile.js`) senza il passo 4;
- il blocco del segreto per le modifiche (`ld-cs-*`) preso da `loader.js`.

**7. Contenitori che ricevono sezioni senza nascere da zero**
- **Modelli**:
  - nuova sottoscheda **Benchmark** (`bn-section`, `bench.js`);
  - in Qwen Loader il riquadro `st-models` (`models.js`) e il motore acceso o spento (`admin.js`, blocco `adm.engine`);
  - in Servizi vocali i riquadri di `voice.js` (modelli di supporto e cartella).
- **Connettori**:
  - `st-caps-body` (`capabilities.js`), diviso nelle sottoschede;
  - `st-imp-body` (`imported.js`) come sottoscheda **Importati**;
  - `sk-section` (`skills.js`) dentro la sottoscheda Skill;
  - la sottoscheda «Providers» rinominata **Fonti e ricerca online**.
- **Conoscenza**: nuova sottoscheda **Impostazioni generali** con `rgset-section` (`ragsettings.js`, `ragimages.js`, `ragpostgres.js`).
- **Contatti**: il campo `vo-tel-contacts`, come numeri dei contatti.
- **Piani**: `st-planner` (filtro nel cloud, `plans.js:1589`).

**Escono da Impostazioni:** `st-load` (si toglie), `st-models`, `st-caps`, `st-imp`, `sk-section`, `rgset-section`, `st-planner`, `bn-section` e le voci `models`, `skills`, `knowledge`, `privacy`, `mobile`, `voice`, `benchmarks`, `admin` di `GROUPS.settings`.
