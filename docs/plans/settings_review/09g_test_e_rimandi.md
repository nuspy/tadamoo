# 9G. Test statici, palette e rimandi da cambiare

## 9G.1 Test statici delle pagine (`serve/tests/test_*_page.py`) che controllano stringhe destinate a cambiare

Gli 87 test di pagina sono stati letti cercando gli id delle sezioni, `data-sub`, le voci di `subtabs.js`, `settingsAt` e i nomi delle schede.
Qui ci sono solo quelli che cambiano. Gli altri controllano stringhe che restano.

| Test | Riga | Stringa controllata oggi | Cosa diventa |
|---|---|---|---|
| `test_ask_card_page.py` | 46-49 | `id="iq-root"`; `data-sub="inference"` nella fetta da `iq-section` a `iq-root` | `data-sub="assistant"` |
| `test_benchmarks_page.py` | 20 | `<section class="sec stbench" data-sub="benchmarks" id="bn-section"` | sottoscheda di Modelli: la sezione esce da `view-settings`, e il markup va riscritto come pannello di `view-loader` |
| `test_benchmarks_page.py` | 21 | `id="bn-root"` | resta, se l'id si tiene |
| `test_benchmarks_page.py` | 24 | `id: "benchmarks", view: "settings"` in `subtabs.js` | sparisce: diventa un bottone `sub-bench` nella barra di Modelli (`index.html:1115-1121`) |
| `test_benchmarks_page.py` | 25 | `settingsAt("bn-h", "benchmarks")` in `shell.js` | la palette apre Modelli > Benchmark (9G.2) |
| `test_heavy_page.py` | 26 | `id="hv-root"` | resta (la sezione cambia solo `data-sub`) |
| `test_media_page.py` | 26 | `id="md-root"` | resta, se `md-root` va dentro `hv-section`; altrimenti nuovo id |
| `test_vram_page.py` | 26 | `id="vq-root"` | resta se l'id si tiene, ma dentro Monitor > VRAM Explorer, non in `view-settings` |
| `test_optimize_page.py` | 209-215 | la fetta da `ps-section` a `iq-section`; `<div class="po" id="po-set" data-po></div>`; `ps-set` prima di `po-set`; `data-t="po.tip"`; almeno 3 `data-sub="inference"` | `po-set` e `ps-set` diventano righe in sola lettura (risposta 2), quindi markup nuovo; `data-sub="assistant"` |
| `test_prompt_switch_page.py` | 157 | `settingsLabelHidden` (l'etichetta della copia in Impostazioni) | da rivedere con la sola lettura |
| `test_prompt_switch_page.py` | 213-218 | `id: "inference"` in `subtabs.js`; `ps-section` prima di `iq-section`; `data-sub="inference" id="iq-section"`; almeno 3 `data-sub="inference"` | `id: "assistant"`; `data-sub="assistant"` |
| `test_phones_page.py` | 14-18 | `id="mb-section"`; `<section class="sec stmobile" data-sub="mobile"`; `{ id: "mobile", view: "settings"` | `data-sub="network"`; la voce `mobile` esce da `GROUPS.settings` |
| `test_telegram_page.py` | 18 | `<section class="sec stvoice" data-sub="voice" id="tgm-section" aria-labelledby="tgm-h"` | la sezione va nella nuova vista `view-channels`, senza `data-sub="voice"` |
| `test_telegram_page.py` | 22 | `settingsAt("tgm-h", "voice")` | la palette apre Canali di messaggi > Telegram |
| `test_telegram_page.py` | 57-58 | `api("POST", "api/permission-level", { channel: "telegram", level: sel.value })` e `api("GET", "api/permission-level")` in `telegram.js` | escono da `telegram.js` e vanno nello script della pagina Permessi; il test controlla quel file |
| `test_voice_page.py` | 18-19 | `<section class="sec stvoice" data-sub="voice" id="vo-section" aria-labelledby="vo-h"`; `id="vo-root"` | i riquadri vanno in Modelli > Servizi vocali (`ld-voicesvc`); `vo-section` sparisce |
| `test_voice_page.py` | 22-23 | `{ id: "voice", view: "settings", label: () => T("sub.voice") }`; `settingsAt("vo-h", "voice")` | spariscono; la voce `voice` diventa un gruppo di `GROUPS` legato alla scheda Voce e avatar |
| `test_voice_page.py` | 81 | `.vo-root .btn { min-height: 44px; min-width: 44px;` | resta, se la classe `vo-root` resta sui riquadri spostati |
| `test_voice_subtabs_page.py` | tutto (18-55) | `vbs-tabs`, `data-vbs`, `vbs.<chiave>` (6), `vbs-panel-*`, `tadamoo:voicesub`, `document.body.dataset.vbsSub`, le quattro sezioni in `voicesubtabs.js` | il test si toglie insieme a `voicesubtabs.js`. Lo sostituisce un test del gruppo `voice` in `subtabs.js` con le 5 sottoschede. |
| `test_voice_tab_page.py` | 24 | il bottone `tab-voice` con `data-t="tab.voice">Voice</button>` | il testo di riserva diventa «Voice and avatar»; `tab.voice` cambia valore in `i18n.js` |
| `test_voice_tab_page.py` | 29-30 | `id="vb-section"` con `data-sub="voice"` | `vb-section` va in `view-voice`, nelle sottoschede Conversazione vocale, Avatar e Riunioni |
| `test_voice_tab_page.py` | 63-65 | `api("POST", "api/permission-level", { channel: "voice", level: m })` e `api("GET", "api/permission-level")` in `voicetab.js` | escono da `voicetab.js` e vanno nello script della pagina Permessi |
| `test_voice_tab_page.py` | 115 | `.vt-root .btn, .vb-root .btn { min-height: 44px; …` | resta, se le classi restano |
| `test_voice_avatar_page.py` | 33 | `window.VoiceAvatar.settingsCard(api)` in `voicetab.js` | resta se `paintSettings` resta in `voicetab.js`; cambia file se i pannelli vanno in uno script nuovo |
| `test_voice_avatar_engines_page.py` | 30-31 | `window.VoiceEngines.settingsCard(api)` in `voicetab.js`, dopo `VoiceAvatar.settingsCard` | come sopra |
| `test_voice_enhance_page.py` | 29-32 | `window.VoiceEnhance.settingsCard(api)` in `voicetab.js`, dopo `VoiceAvatar.settingsCard` | come sopra |
| `test_voice_meetings_page.py` | 198 | `@media (min-width: 1000px)` con `#vt-card-meetings` | cambia, se la scheda delle riunioni lascia la griglia `vt-grid` per la sottoscheda Riunioni |

**Test che restano verdi senza cambiamenti:**
- `test_lessons_page.py` (`data-sub="memories" id="ls-section"`, `settingsAt("ls-h", "memories")`);
- `test_memories_page.py`;
- `test_personas_page.py`;
- `test_sessions_base_page.py` (`data-sub="general" id="sb-section"`);
- `test_websearch_page.py`;
- `test_voice_loader_page.py`.

## 9G.2 Test fuori dalle pagine che cambiano

| Test | Riga | Stringa | Cosa diventa |
|---|---|---|---|
| `test_settings.py` | 273-274 | tra gli id che devono restare in Impostazioni: `st-load`, `st-run`, `st-open-loader`, `st-models` | `st-load`, `st-run` e `st-open-loader` si tolgono (B1); `st-models` va in Modelli (B2) |
| `test_settings.py` | 284 | nessun `#st-` in `loader.js` | resta valido, se il riquadro spostato prende un id `ld-…` |
| `test_settings.py` | 286-288 | «il modello predefinito si sceglie in Impostazioni», `id="st-defmodel"` in `models.js`, nessun `dirsEditor("ldx"` | si riscrive: il modello predefinito e le cartelle stanno in Modelli > Qwen Loader |
| `test_view_subtabs.py` | 20 | `const TAB_OF = { hardware: "stats", …, wallet: "settings" };` | resta per `wallet`; servono le voci per le sottoschede di `voice` e `channels`, se usano `TAB_OF` |
| `test_view_subtabs.py` | 28 | `settings: [ … sub.general … sub.models … sub.privacy … tab.wallet` | il nuovo ordine: `sub.general`, `sub.assistant`, `sub.permissions`, `sub.personas`, `sub.memories`, `sub.websearch`, `sub.network`, `sub.system`, `tab.wallet` |
| `test_view_subtabs.py` | 36 | i valori ammessi di `data-sub` | `general`, `assistant`, `permissions`, `personas`, `memories`, `websearch`, `network`, `system` |

## 9G.3 La palette (`shell.js:79-92`, `settingsAt`)

`settingsAt(id, sub)` apre solo Impostazioni. Per le voci che vanno in altre schede serve un aiuto uguale, per vista e sottoscheda.

| Riga | Oggi | Diventa |
|---|---|---|
| 79 | `pal.set.lang` → `st-lang-h`, `general` | resta |
| 80 | `pal.set.ui` → `st-ui-h`, `general` | resta |
| 81 | `pal.set.folders` → `st-models`, `models` | Modelli > Qwen Loader, riquadro delle cartelle |
| 82 | `pal.set.skills` → `sk-h`, `skills` | Connettori > Skill |
| 83 | `pal.set.cloud` → `st-planner-h`, `privacy` | Piani > Filtro nel cloud |
| 84 | `pal.set.mobile` → `mb-h`, `mobile` | `mb-h`, `network` |
| 85 | `pal.set.memories` → `me-h`, `memories` | resta |
| 86 | `pal.set.personas` → `pe-h`, `personas` | resta |
| 87 | `pal.set.lessons` → `ls-h`, `memories` | resta |
| 88 | `pal.set.websearch` → `ws-h`, `websearch` | resta |
| 89 | `pal.set.voice` → `vo-h`, `voice` | Voce e avatar > Conversazione vocale |
| 90 | `pal.set.telegram` → `tgm-h`, `voice` | Canali di messaggi > Telegram |
| 91 | `pal.set.bench` → `bn-h`, `benchmarks` | Modelli > Benchmark |
| 92 | `pal.set.prompt` → `ps-h`, `inference` | la barra della Chat (`ps-chat`), oppure `ps-h`, `assistant` in sola lettura |

**Da aggiungere:** Permessi, Sistema, Rete e accesso, Assistente.

## 9G.4 Testi che nominano un percorso di Impostazioni (`i18n.js`, in tutte e due le lingue)

25 chiavi. Fra parentesi il posto nominato oggi.

- **Già sbagliati oggi:**
  - `vl.noengine`, `ln.help` (Providers, che sta in Modelli);
  - `vw.owner.help` (Contatti, che è una scheda principale).
- **Da cambiare insieme al passo che sposta la sezione:**
  - `cd.gate.off` (Generale → Assistente);
  - `cold.help`, `sp.none` (Skill → Connettori);
  - `cs.browsing.default` (Ricerca web, resta);
  - `cs.browsing.default2` (Portafoglio, resta);
  - `cv.src.none` (Modelli → Modelli > Qwen Loader);
  - `lc.technical.done`, `lk.none`, `su.u.summary_levels.d`, `vi.session` (Inferenza → Assistente);
  - `va.plan.inherit`, `va.q.fallback`, `vm.cal.autojoin.off`, `vm.off.behalf`, `vp.master.off`, `vp.note.virtual_camera_off`, `vp.participate.help`, `vtr.engine.ultralight.help`, `vtr.intro`, `vw.why.features` (Voce o Voce/Avatar → Voce e avatar > sottoscheda);
  - `vlg.voices.oneforall` (Personalità, resta);
  - `vo.tel.phone.warn` (Telefoni → Rete e accesso > Accesso dai telefoni).
- **Etichette da rinominare:**
  - `tab.voice`;
  - `sub.inference` → «Assistente»;
  - `sub.network` → «Rete e accesso»;
  - `me.title` → «Su di te»;
  - `st.lang.title`;
  - `inf.title` (risposta 9);
  - `cx.sub.providers`;
  - `cap.title` su Android.
- **Etichette nuove:** `sub.assistant` (o `sub.inference` con il valore nuovo), `sub.permissions`, `sub.system`, il titolo della scheda Canali di messaggi, le cinque sottoschede di Voce e avatar, `sub.bench` per Modelli, la voce del lettore della Chat (E79).
- **Etichette che spariscono con le voci tolte:** `sub.models`, `sub.skills`, `sub.knowledge`, `sub.privacy`, `sub.mobile`, `sub.voice`, `sub.benchmarks`, `sub.admin`, `vbs.*`. Si tolgono solo quando nessun file le usa più. `test_voice_subtabs_page.py:55` conta oggi le `vbs.*`.

**Commenti in testa agli script** che nominano «Settings > …» e vanno aggiornati con lo spostamento:
`voicetab.js`, `voice.js`, `voicedl.js`, `voicesetup.js`, `voicesubtabs.js`, `capabilities.js`, `imported.js`, `skills.js`, `knowledge.js`, `ragsettings.js`, `memories.js`, `lessons.js`, `gate.js`, `terminal.js`, `infdefault.js`, `heavyjobs.js`, `media.js`, `vrambroker.js`, `sessionsbase.js`, `intake.js`, `sideuses.js`, `langcheck.js`, `summarylevels.js`, `admin.js`, `subtabs.js`.
