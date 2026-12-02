# 9C. Righe: Permessi, Rete e accesso, Canali di messaggi

Colonne: # | Elemento (id o funzione, file) | Etichetta | Rotta | Posto nuovo | Azione

## Impostazioni > Permessi (nuova, risposta 8)

| # | Elemento | Etichetta | Rotta | Posto nuovo | Azione |
|---|---|---|---|---|---|
| C1 | `cs-perm` (radio `name="cs-perm"`, `index.html:772-778`; `agentchat.js` `setChatLevel`) | `cs.perm`, `ag.mode.*` | `api/permission-level` (canale `chat`) | Impostazioni > Permessi > Chat | Sposta il livello del canale. Se il radio cambia la conversazione aperta (`setPerm` con `sid`, `/<sid>/mode`), quella parte resta nel pannello della Chat e nel chip. Va verificato nel passo 3. |
| C2 | `mode-chip` (`agentchat.js:1446`, Maiusc+Tab) | `ch.chip`, `ag.mode.*` | `/<sid>/mode` o `api/permission-level` | Barra della Chat | **Resta**: è il contesto d'uso (4.2) |
| C3 | `cs-allow` (`index.html:783`, `agentchat.js:1483`) | `ag.allow` | browser `tadamoo.chat.allow` | Resta nel pannello della Chat | **Resta**. È lo stesso concetto delle regole di `wl-allow-new` in Portafoglio (`api/wallet/allow-rules`), ma salvato altrove. Lo segnalo come doppione di concetto; la risposta 8 lascia il Portafoglio com'è. |
| C4 | `voicetab.js` `permission()`, radio `vb-perm-<livello>` | `vt.perm`, `ag.mode.*`, `lvl.where.voice` | `api/permission-level` (canale `voice`) | Impostazioni > Permessi > Voce | Sposta. Esce dal pannello Conversazione vocale. |
| C5 | `tgm-level` (`telegram.js:93`) | `tgm.level`, `lvl.where.telegram` | `api/permission-level` (canale `telegram`) | Impostazioni > Permessi > Telegram | Sposta |
| C6 | `tm-mode` (`terminal.js`) | `tm.mode` | `api/terminal` (`mode`) | Impostazioni > Permessi > Riga di comando | Sposta. Il resto di `terminal.js` va in Canali di messaggi. |
| C7 | `mb-chooses` (`mobile.js:170`) | `mb.lim.chooses` | `api/remote/limits` (`phone_chooses`) | Impostazioni > Permessi > Telefoni | Sposta |
| C8 | `mb-maxmode` | `mb.lim.mode` | `api/remote/limits` (`max_mode`) | come C7 | Sposta |
| C9 | `mb-rules` | `mb.lim.rules` | `api/remote/limits` (`rules`) | come C7 | Sposta |
| C10 | `capabilities.js` `choose(…, "tool_calls")` | `ma.set.calls` | `api/capabilities/settings` (`apps.tool_calls`) | Impostazioni > Permessi > App MCP | Sposta (stessa riga di B11) |

Nella pagina Permessi non entrano, per la risposta 8:
- l'approvazione delle telefonate (E43, E44);
- «consenti ai programmi di far entrare il bot» (E68);
- Rule of Two, libertà di esecuzione e regole del Portafoglio (M55, M56, M57).

## Impostazioni > Rete e accesso

**Ascolto del server** (sezione `nw-section`, `network.js`)

| # | Elemento | Etichetta | Rotta | Posto nuovo | Azione |
|---|---|---|---|---|---|
| C11 | `nw-host` | `nw.f.host` | `api/network` (`host`, cioè `server.host`) | Impostazioni > Rete e accesso > Ascolto del server | Resta. La sezione cambia titolo in «Ascolto del server». |
| C12 | `nw-port` | `nw.f.port` | `api/network` (`port`, cioè `server.port`) | come C11 | Resta: è il posto unico della porta (D1). |
| C13 | `nw-public` | `nw.f.public_name` | `api/network` (`public_name`) | come C11 | Resta |
| C14 | `nw-allowed` | `nw.f.allowed_hosts` | `api/network` (`allowed_hosts`) | come C11 | Resta |
| C15 | `nw-scheme` e prova (`nw-results`) | `nw.scheme`, `nw.test` | `api/network/test` | come C11 | Resta |
| C16 | `nw-key-cur`, `nw-key-new`, `nw-key-again` | `nw.key.cur`, `nw.key.new`, `nw.key.again` | `api/server-key` | come C11 | Resta |
| C17 | `nw-wiz-<scelta>` (impostazione passo per passo) | `nw.wiz.title`, `nw.wiz.q` | `api/network` | come C11 | Resta |

**Accesso dai telefoni** (sezione `mb-section`, `mobile.js`, passi 1-3)

| # | Elemento | Etichetta | Rotta | Posto nuovo | Azione |
|---|---|---|---|---|---|
| C18 | `mobile.js`, Tailscale: installa, collega, accedi | `mb.ts.install`, `mb.ts.connect`, `mb.ts.open` | `api/remote/tailscale/install`, `api/remote/tailscale/up` | Impostazioni > Rete e accesso > Accesso dai telefoni | Sposta da Telefoni |
| C19 | `mobile.js`, interruttore «i telefoni possono collegarsi» | `mb.allow.label` | `api/remote` | come C18 | Sposta |
| C20 | `mb-listen`, `mb-listen-ip` | `mb.listen.label`, `mb.listen.ip` | `api/remote/listen` | come C18 | Sposta. **Rinomina** in «Ascolto per i telefoni» (4.9). |
| C21 | `mb-name`, `mb-len`, Crea una chiave | `mb.keys.name`, `mb.keys.len`, `mb.keys.make` | `api/remote/keys/create` | come C18 | Sposta |
| C22 | `mobile.js`, per ogni chiave: Mostra, Rinnova, Togli | `mb.keys.show`, `mb.keys.renew`, `mb.keys.revoke` | `api/remote/keys/show`, `/renew`, `/revoke` | come C18 | Sposta |
| C23 | il passo 4 «Cosa può avviare un telefono» | `mb.lim.title` | `api/remote/limits` | Impostazioni > Permessi | Sposta (righe C7-C9). I passi si rinumerano 1-3. |

**Segreto per le modifiche**: le righe B48 (`ld-cs-*`).

## Scheda principale «Canali di messaggi» (nuova, risposta 3)

**Sottoscheda Telegram** (sezione `tgm-section`, `telegram.js`)

| # | Elemento | Etichetta | Rotta | Posto nuovo | Azione |
|---|---|---|---|---|---|
| C24 | `tgm-token`, Salva, Togli | `tgm.token`, `tgm.save`, `tgm.remove` | `api/telegram/token` | Canali di messaggi > Telegram | Sposta da Voce/Avatar > Chat |
| C25 | Prova del bot | `tgm.test` | `api/telegram/test` | come C24 | Sposta |
| C26 | `tgm-enabled` | `tgm.enable` | `api/telegram/settings` (`enabled`) | come C24 | Sposta |
| C27 | `tgm-add` ed elenco delle persone ammesse | `tgm.allow`, `tgm.allow.add`, `tgm.add` | `api/telegram/allow` (`add`, `remove`) | come C24 | Sposta |
| C28 | mittenti ignorati: Autorizza, Scarta | `tgm.pair`, `tgm.authorise`, `tgm.dismiss` | `api/telegram/pairing` | come C24 | Sposta |
| C29 | `tgm-home` | `tgm.home` | `api/telegram/settings` (`home`) | come C24 | Sposta |
| C30 | messaggio di prova | `tgm.sendtest` | `api/telegram/send-test` | come C24 | Sposta |
| C31 | Importa da Hermes | `tgm.import` | `api/telegram/import` | come C24 | Sposta |
| C32 | `tgm-move`, `tgm-pop` (barra della Chat, «Trasferisci su Telegram») | `tgm.move`, `tgm.back` | `api/agent/sessions/<id>/…` | Barra della Chat > Altro | **Resta**: agisce sulla conversazione aperta |

**Sottoscheda Riga di comando** (sezione `tm-section`, `terminal.js`). Il posto è una mia scelta: vedi `09_checklist.md`, contenitore 2.

| # | Elemento | Etichetta | Rotta | Posto nuovo | Azione |
|---|---|---|---|---|---|
| C33 | `tm-prefix` | `tm.prefix` | `api/terminal` (`prefix`) | Canali di messaggi > Riga di comando | Sposta da Generale |
| C34 | `tm-color` | `tm.color` | `api/terminal` (`color`) | come C33 | Sposta |
| C35 | `tm-server` | `tm.server` | `api/terminal` (`server`) | come C33 | Sposta |
| C36 | `tm-key` e Togli la chiave | `tm.key`, `tm.key.clear` | `api/terminal` (`key`) | come C33 | Sposta |
| C37 | Torna ai valori predefiniti | `tm.defaults` | `api/terminal` | come C33 | Sposta. Nel nuovo posto non deve rimettere `mode`, che ora sta in Permessi: oggi i valori predefiniti includono `mode` (`terminal.js` `defaults.onclick`). |

Questo file conta **37 righe**.
