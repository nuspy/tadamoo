# Echo smart home — note, 14-15 dicembre 2026

Obiettivo: sostituire Alexa sui due Echo di famiglia con un cervello TaDaMoo, partendo dallo sblocco
hardware. Questo file raccoglie quello che abbiamo trovato finché non riprendiamo.

## I due dispositivi

| Dispositivo | Modello | Nome in codice | DSN | Seriale USB/fastboot |
|---|---|---|---|---|
| Echo Dot 3ª gen refresh (2019-2020) | C78MP8 | `crumpet` | `G2A1 4Q04 9437 02PE` | `G0911W07934417VM` |
| Echo 3ª gen (2019) | R9P2A5 | `pascal` | da leggere | da leggere |

Il prefisso del seriale fastboot (`G0911`) è quello discusso nel thread sotto: è nel gruppo di unità
dove **il BROM non si raggiunge mai**, solo fastboot. Il DSN (`G2A1...`) è un numero diverso, stampato
sulla confezione/etichetta Amazon — non va confuso col seriale fastboot.

## Pad USB/UART del crumpet (C78MP8)

Sotto la base, da echo-dot-assist issue #135:

| Pad | Funzione | Colore filo standard USB |
|---|---|---|
| TM5 | D+ | verde |
| TM4 | D− | bianco |
| TM3 | Massa | nero |
| TM45 | UART TX | — |
| TM44 | UART RX | — |

UART a 921600 8N1, 1,8 V (serve un adattatore a 1,8 V, non 3,3 V). **Mai collegare il filo rosso (5 V)**:
il Dot si alimenta dal suo adattatore originale.

Per pascal (R9P2A5) non esiste ancora una mappa dei pad pubblicata: da trovare col multimetro,
a dispositivo spento, prima massa poi i due pad USB per continuità verso la porta interna.

## Repository clonati (in questa cartella)

- **`firebreak/`** — origin `github.com/bboe/firebreak`. Lo strumento che sblocca il bootloader,
  esegue gli exploit pubblicati da R0rt1z2 su XDA. Supporta: Echo Dot 2 (biscuit), Echo 2 (radar),
  Echo Dot 3 2018 (donut), Echo Spot 1ª gen (rook), Echo Show 5 2ª gen (cronos).
  **Non supporta ancora**: crumpet, pascal, doebrite — `firebreak/docs/devices.md` dice per
  entrambi "No kit here unlocks it, and no route reaches it."
- **`echo-dot-codex/`** — origin `github.com/adenta/echo-dot-codex` (si presenta come
  "echo-dot-assist" nel proprio README). Il demone che sostituisce Alexa con `hassmic`, satellite
  Home Assistant via ESPHome native API (porta 26053, default) o Wyoming (porta 16700). Mantiene
  i microfoni/AEC/motore di sveglia di Amazon, sostituisce solo il client Alexa — **non è un
  firmware che rimpiazza Fire OS per intero**. Tabella `devices/README.md`: crumpet e doebrite
  "not started", donut/biscuit/radar supportati.

Nota: `Gamer92000/echo-dot-assist` è un repository diverso (forse l'originale di cui
`echo-dot-codex` è fork/rename) — non ancora clonato qui, ha la issue #135 sotto.

## Correzione importante: R0rt1z2 e "non automatizzare"

Una nota di memoria precedente diceva che R0rt1z2 chiede di non automatizzare né ripubblicare i
passi di sblocco. **Non trovo nessuna fonte che lo confermi** — né nei suoi repository
(`amonet`, `amonet-koboreru`, `kamakiri`), né nel thread dell'issue #135. Ritirata come
affermazione non verificata. Resta valida la prudenza generale (rischio di brick reale), non come
richiesta sua esplicita.

## Issue #135 — Willing to help bring Echo Dot 3 (C78MP8) support

<https://github.com/Gamer92000/echo-dot-assist/issues/135>

Riassunto di quello che l'utente ha incollato (parziale: ~104 commenti tra metà e fine non inclusi):

- **BROM dipende dall'esemplare, non è universale.** Seriali `G090...` → BROM raggiungibile col
  pulsante azione (`0E8D:0003`). Seriali `G0911...` (il nostro!) → BROM mai raggiungibile, solo
  fastboot (`0BB4:0C01`). Ipotesi nel thread (non confermata): dipende dalla data di produzione
  del SoC.
- **crumpet ha NAND (SLC, Micron o Toshiba), non eMMC.** È la differenza hardware chiave rispetto a
  donut: i payload esistenti (kamakiri-donut, mtkclient generico) parlano solo eMMC (MSDC) e
  falliscono su scheda NAND.
- **Tre build di preloader viste nel thread**, con stato diverso:
  - 2021 (`eb725ec-20210326_040236` o simile) — vulnerabile (amonet-koboreru, buco in `part_load`).
  - 2022-03 (`2c5287d-20220323_062523`) — vulnerabile con un bug diverso: un campo `tee1` con
    `maddr=0xFFFFFFFF` e `name="lk"` bypassa il controllo di sovrapposizione e dà root dal solo
    fastboot (nessun BROM necessario), scoperto da `NotNBR` il 14 nov.
  - 2023 (`6f7225e-20230407_...`) — ritenuto non più vulnerabile (BROM non si espone nemmeno).
- **FixupElectronik (~un mese fa)**: C78MP8 completamente rootato con `hassmic` adattato,
  funzionante come satellite Home Assistant reale (ESPHome cifrato, parola di sveglia locale "hey
  mate", microfono e altoparlante ok, sopravvive al riavvio). Partiva da un'unità con BROM
  raggiungibile (serie vecchia, SoC 2019). Aveva offerto una PR per `devices/crumpet` ma l'ha messa
  **"on hold"** (motivo non visibile nel testo incollato).
  - Limiti dichiarati: parte da un'unità già sbloccata/rootata, non sblocca un Echo di fabbrica;
    accetta solo il profilo testato (NAND Micron, firmware NS6564, preloader 2021); non ancora
    provato su una seconda unità.
- Più utenti recenti (`oNIenSis`, `MDJGyurgeiz`, `baudneo`) con unità **G0911** (come la nostra):
  bloccati allo stesso punto nostro — solo fastboot, nessun BROM, preloader 2022-03, antirollback
  0x0001 su pl/lk/tee, NAND Toshiba `TC58NVG2S0HBAI4`.
- **`bboe` (maintainer) ha condiviso un dock a pogo-pin stampabile in 3D**, per collegarsi ai pad
  senza saldare: <https://space.snapmaker.com/en/model/57322-echo-dot-gen-3-programming-dock-pogo-pin>
  e <https://github.com/bboe/3dprints/tree/main/Echo_Dot_Gen3_Programming_Dock>.
- **Issue #178** sullo stesso repository: *"Echo 3rd gen (R9P2A5, pascal)"* — è il nostro secondo
  dispositivo. **Da leggere**, non ancora fatto.

## Tentativo di lettura di oggi (15 dic)

- Windows aveva in cache una voce storica "MT65xx Preloader" (`0E8D:2000`) da una connessione
  precedente — non era un dispositivo presente, un mio primo controllo l'ha riportato per errore.
- Un controllo successivo ha davvero visto il Dot in **fastboot** (`0BB4:0C01`, seriale
  `G0911W07934417VM`), ma con stato driver **"Error"** in Windows: serve legare l'interfaccia a
  **WinUSB** con Zadig prima che `fastboot getvar all` possa rispondere. Non ancora fatto (in attesa
  di scelta tra farlo io o l'utente).
- Da lì in poi, più tentativi non hanno più rilevato nessun dispositivo, nemmeno una connessione
  breve (controllato anche nel registro eventi di Windows, Kernel-PnP, nessuna voce). Il contatto
  fisico sui pad non regge: l'utente tiene i tre fili a mano e non sempre riesce a mantenerli fermi.

## Da fare, ripresa di domani

1. **Contatto fisico stabile** prima di tutto: pinzette a coccodrillo, nastro Kapton, o il dock a
   pogo-pin di `bboe` — tenerli a mano non basta. Un test di continuità col multimetro prima di
   collegare l'USB aiuta a sapere se il contatto c'è senza bisogno di Windows.
2. **Sistemare il driver con Zadig** (WinUSB sull'interfaccia `0BB4:0C01`) per poter leggere
   `fastboot getvar all` — deciso di farlo appena il contatto regge stabilmente.
3. **Leggere `fastboot getvar all`** e confrontare `pl_build_desc`/`lk_build_desc`/`antirback_*`
   con le tre build note (2021/2022-03/2023) per sapere in quale caso rientra il nostro esemplare.
4. **Leggere la issue #178** (pascal, R9P2A5) — stesso procedimento di oggi: l'utente la incolla,
   la analizzo.
5. Se il nostro esemplare risulta sul preloader 2022-03: valutare l'exploit di `NotNBR` (via
   fastboot, nessun BROM necessario) come via più probabile.
6. **Attenzione all'eFuse anti-rollback** (oggi a 0x0001 su pl/lk/tee): può solo salire, mai
   scendere. Nessuna scrittura o avvio di immagini con versione più alta finché non lo verifichiamo
   di nuovo. Tutto quello che abbiamo fatto finora è stato in sola lettura.
