# 9D. Righe: Memorie, Personalità, Ricerca web, Portafoglio

Colonne: # | Elemento (id o funzione, file) | Etichetta | Rotta | Posto nuovo | Azione

## Impostazioni > Memorie (resta)

**Su di te** (sezione `me-section`, `memories.js`; titolo da «Memorie» a «Su di te»)

| # | Elemento | Etichetta | Rotta | Posto nuovo | Azione |
|---|---|---|---|---|---|
| M1 | `memories.js:63` `check(…)` lungo termine: impara | `me.learn` | `api/memories/settings` (`learn_long`) | Impostazioni > Memorie > Su di te | Resta. **Rinomina** il titolo della sezione `me.title`. |
| M2 | lungo termine: usa nelle risposte | `me.use` | `api/memories/settings` (`use_long`) | come M1 | Resta |
| M3 | breve termine: impara | `me.learn` | `api/memories/settings` (`learn_short`) | come M1 | Resta |
| M4 | breve termine: usa nelle risposte | `me.use` | `api/memories/settings` (`use_short`) | come M1 | Resta |
| M5 | `weightsBlock(kind)`, un menu per sezione | `me.w.title`, `me.w.*` | `api/memories/settings` (`weights`) | come M1 | Resta |
| M6 | blocco «Modelli che non sono su questo PC» | `me.cloud.title`, `me.cloud.allow`, `me.cloud.off` | `api/memories/settings` (`cloud_ok`) | come M1 | Resta |
| M7 | note: `me-ak`, `me-at` (aggiungi); modifica, cancella, conferma; filtri `me-fk`, `me-fs`, `me-fq` | `me.add`, `me.edit`, `me.delete` | `api/memories`, `/item`, `/delete`, `/confirm` | come M1 | Resta |
| M8 | cosa è stato imparato di recente, cancella tutto | `me.log.title` | `api/memories/clear` | come M1 | Resta |
| M9 | schede delle conversazioni passate | `me.cards.title` | `api/memories/cards` | come M1 | Resta |
| M10 | esporta in Markdown | `me.export.title`, `me.export.go` | `api/memories/export` | come M1 | Resta |

**Note di progetto e wiki** (sezione `kn-section`, `knowledge.js`)

| # | Elemento | Etichetta | Rotta | Posto nuovo | Azione |
|---|---|---|---|---|---|
| M11 | `kn-score` | `kn.score` | `api/knowledge` (`memory_min_score`) | Impostazioni > Memorie > Note di progetto e wiki | Resta |
| M12 | `kn-notes` | `kn.count` | `api/knowledge` (`memory_notes`) | come M11 | Resta |
| M13 | `kn-budget` | `kn.budget` | `api/knowledge` (`memory_budget_tokens`) | come M11 | Resta |
| M14 | interruttore della wiki | `kn.wiki.on` | `api/knowledge` (`wiki_enabled`) | come M11 | Resta |
| M15 | `kn-wurl` | `kn.wiki.url` | `api/knowledge` (`wiki_url`) | come M11 | Resta |
| M16 | `kn-wproj` | `kn.wiki.project` | `api/knowledge` (`wiki_project`) | come M11 | Resta |
| M17 | Verifica la connessione | `kn.wiki.check` | `api/knowledge/wiki-check` | come M11 | Resta |
| M18 | `kn-folder` | `kn.ref.folder` | `api/knowledge` (`reference_folder`) | Impostazioni > Memorie | **Resta** (risposta 4: si verifica dopo Code Mode) |
| M19 | `kn-strategy` | `kn.ref.strategy` | `api/knowledge` (`reference_strategy`) | come M18 | **Resta** (risposta 4) |
| M20 | Ripristina i valori delle note | `kn.defaults` | `api/knowledge` | come M11 | Resta |

**Lezioni** (sezione `ls-section`, `lessons.js`)

| # | Elemento | Etichetta | Rotta | Posto nuovo | Azione |
|---|---|---|---|---|---|
| M21 | `ls-folder` | `ls.folder` | `api/lessons` | Impostazioni > Memorie > Lezioni | Resta |
| M22 | per ogni lezione: modifica, fissa, sblocca, cancella | `ls.edit`, `ls.pin`, `ls.unpin`, `ls.delete` | `api/lessons/<id>` | come M21 | Resta |
| M23 | promuovi in AGENTS.md | `ls.promote`, `ls.promote.go` | `api/lessons/promote`, `api/lessons/append_agents` | come M21 | Resta |
| M24 | aggiungi una lezione, `ls-as` (dove tenerla) | `ls.add.title`, `ls.add.scope` | `api/lessons` | come M21 | Resta |
| M25 | prossimi passi dopo un compito | `ls.steps.title` | `api/next-steps` | come M21 | Resta |

## Impostazioni > Personalità (resta, ed è l'unico posto della voce e dell'avatar)

| # | Elemento | Etichetta | Rotta | Posto nuovo | Azione |
|---|---|---|---|---|---|
| M26 | elenco, nuova personalità, colleghi pronti (`personas.js`) | `pe.list.title`, `pe.new`, `pe.presets` | `api/personas`, `api/personas/presets` | Impostazioni > Personalità | Resta |
| M27 | `pe-f-name` | `pe.f.name` | `api/personas/<slug>/update` | come M26 | Resta |
| M28 | `pe-f-lang` | `pe.f.language` | come M27 | come M26 | Resta |
| M29 | `pe-f-engine` | `pe.f.engine` | come M27 | come M26 | Resta: posto unico del motore della voce (D6) |
| M30 | `pe-f-voice` | `pe.f.voice` | come M27 | come M26 | Resta: posto unico della voce (D6) |
| M31 | `pe-f-avatar` | `pe.f.avatar` | come M27 | come M26 | Resta: posto unico dell'avatar (D6) |
| M32 | `pe-f-system` | `pe.f.system` | come M27 | come M26 | Resta |
| M33 | `pe-f-talk` | `pe.f.personality` | come M27 | come M26 | Resta |
| M34 | `pe-f-profile` | `pe.f.profile` | come M27 | come M26 | Resta |
| M35 | Elimina questa personalità | `pe.delete` | `api/personas/<slug>/delete` | come M26 | Resta |
| M36 | note della personalità: `pe-ak`, `pe-at`, filtri `pe-fk`, `pe-fs`, `pe-fq` | `pe.mem.title`, `me.add` | `api/personas/<slug>/memory/<azione>` | come M26 | Resta |
| M37 | `pe-learn-on` | `pe.learn.on` | `api/personas/<slug>/update` (`learn`) | come M26 | Resta |
| M38 | dimentica ciò che è stato imparato; cancella tutte le note | `pe.learn.forget`, `pe.mem.clear` | `api/personas/<slug>/memory/…` | come M26 | Resta |

Arriva qui anche «Importa da callAPIcall» (riga E33).

## Impostazioni > Ricerca web (resta)

| # | Elemento | Etichetta | Rotta | Posto nuovo | Azione |
|---|---|---|---|---|---|
| M39 | `ws-engine` | `ws.engine.label` | `api/websearch/select` | Impostazioni > Ricerca web | Resta |
| M40 | per ogni servizio `ws-card-<id>`: usa per cercare, usa come lettore | `ws.use.search`, `ws.use.reader` | `api/websearch/select` (`provider`) | come M39 | Resta |
| M41 | chiave cloud di un servizio | `ws.cloud.title` | `api/websearch/key` | come M39 | Resta |
| M42 | installazione su questo PC: piano, installa, ferma, prova, togli | `ws.mode.group` | `api/websearch/plan`, `/install`, `/job`, `/stop`, `/test`, `/uninstall` | come M39 | Resta |
| M43 | lettore delle pagine che rifiutano lo scaricamento | `ws.reader.label` | `api/websearch/select` | come M39 | Resta |
| M44 | motori personalizzati `ws-c-<n>`: aggiungi, modifica, togli | `ws.custom.name`, `ws.custom.url` | `api/websearch/custom` | come M39 | Resta |
| M45 | `dw-on` | `dw.on` | `api/darkweb` (`darkweb`) | Impostazioni > Ricerca web > Dark web | Resta |
| M46 | `dw-search`, `dw-read`, `dw-browse`, `dw-watches` | `dw.search`, `dw.read`, `dw.browse`, `dw.watches` | `api/darkweb` | come M45 | Resta |
| M47 | `dw-leaks-on`, `dw-leaks`, `dw-leak-add` | `dw.leaks`, `dw.leaks.add` | `api/darkweb`, `api/darkweb/leaks` | come M45 | Resta |
| M48 | `dw-custom` (siti propri) | `dw.custom.enabled`, `dw.custom.add` | `api/darkweb/custom` | come M45 | Resta |
| M49 | Tor: installa, avvia, ferma | `dw.tor.install`, `dw.tor.start`, `dw.tor.stop` | `api/darkweb/tor/…` | come M45 | Resta |
| M50 | browser usato quando serve | `dw.nav` | `api/darkweb` | come M45 | Resta |

## Portafoglio (vista propria, resta)

| # | Elemento | Etichetta | Rotta | Posto nuovo | Azione |
|---|---|---|---|---|---|
| M51 | campi `wl-f-<campo>` di carte, dati, accessi, segreti; `wl-rm-<id>` | `wl.*` | `api/wallet/entry`, `api/wallet/entry/delete` | Impostazioni > Portafoglio | Resta |
| M52 | `wl-guard` | `wl.guard` | `api/wallet/entry` | come M51 | Resta |
| M53 | sistemi di pagamento e limiti | `wl.*` | `api/wallet/system`, `api/wallet/system/remove` | come M51 | Resta |
| M54 | pagamenti automatici, con `wl-ack` | `wl.w.title`, `wl.w.read` | `api/wallet/grant`, `api/wallet/revoke` | come M51 | Resta |
| M55 | `wl-two` | `wl.two.label` | `api/wallet/rule-of-two` | come M51 | Resta (fuori da Permessi per la risposta 8) |
| M56 | `wl-exec` | `wl.ex.label` | `api/wallet/exec-level` | come M51 | Resta (risposta 8) |
| M57 | `wl-allow-new` e le regole | `wl.allow.add` | `api/wallet/allow-rules` | come M51 | Resta. Vedi C3, doppione di concetto con `cs-allow`. |
| M58 | browser: `wl-br-on`, `wl-br-hide`, `wl-br-priv`, `wl-br-keep`, `wl-br-backend`, `wl-br-consent`, `wl-br-perm`, accedi, dimentica | `wl.br.on`, `wl.br.*` | `api/wallet/browser`, `/signin`, `/forget` | come M51 | Resta |
| M59 | controllo del computer: `wl-cc-on`, `wl-cc-screen`, `wl-cc-backend`, `wl-cc-ad-install` | `wl.cc.on`, `wl.cc.*` | `api/computer`, `api/computer/install` | come M51 | Resta |
| M60 | autenticatore: anteprima, scansione, importa | `wl.*` | `api/wallet/authenticator/…` | come M51 | Resta |
| M61 | copia di sicurezza, ripristino, frase, mostra | `wl.*` | `api/wallet/backup`, `/restore`, `/phrase`, `/reveal`, `api/wallet/import` | come M51 | Resta |


Questo file conta **61 righe**.
