# Capacità apprese: blocchi riusabili

Parte del piano in [index.md](index.md).

Un **blocco** è una sotto-capacità: un pezzo di ricetta che ricorre in compiti diversi (cercare il numero
di un contatto e poi telefonare; creare un documento e poi pubblicarlo).

## Cos'è

Una capacità senza modello di frase. Stessa cartella, stesso formato della ricetta, stesse versioni, stessi
stati, stessi test (tutti tranne `match`). Non parte mai da una frase della persona. La usano:

- **una ricetta**, con un passo `{"use": "<id>@<versione>", "arguments": {...}, "capture": {...}}` al posto
  di `tool`;
- **il modello**, con `run_learned`, in mezzo a un compito qualunque.

## Cosa dà, e cosa no

| | |
|---|---|
| Dentro un compito improvvisato | il modello fa una chiamata invece di una per passo: un blocco di k passi risparmia k−1 turni, anche quando il compito intero non è una ricetta. È il guadagno maggiore: i compiti interi si ripetono poco, i pezzi di più |
| Nessuna ricerca sulla frase | a decidere è il modello, o una ricetta già attiva: il rischio R1 non riguarda i blocchi |
| Manutenzione | uno strumento cambia: si corregge un blocco, non ogni ricetta che contiene quei passi |
| Lettura | ricette più corte nell'elenco |
| Dentro una ricetta composta | nessun turno di modello risparmiato in più: una ricetta intera ne costa uno, composta o no |

## Come nasce (codice)

- **Dalle tracce.** Una sequenza di almeno 2 passi utili consecutivi che compare in compiti con firme
  diverse: stessi strumenti, stessi valori fissi, stessi collegamenti interni tra i passi, e un ultimo passo
  con una prova del successo. Serve lo stesso numero di occorrenze che serve a una capacità, poi la stessa
  generalizzazione e la stessa verifica.
- **Da una capacità.** Quando una ricetta nuova contiene i passi di un blocco attivo, li sostituisce con un
  passo `use`.

Un blocco passa dalla scheda di convenienza come ogni capacità: i turni risparmiati sono i suoi passi meno
uno.

## Regole di composizione

- **Versione fissata.** Una ricetta nomina il blocco con la versione. Una versione nuova del blocco è
  adottata da ogni ricetta solo quando i test di quella ricetta passano con essa; altrimenti la ricetta
  resta sulla vecchia e l'elenco lo dice.
- **Espansione prima dell'esecuzione.** L'interprete riceve la ricetta già espansa in passi semplici. Ogni
  passo passa da `AgentLoop.call_tool` come gli altri: un blocco non è un soggetto dei permessi più di una
  ricetta ([fiducia-ed-errori.md](fiducia-ed-errori.md)). Test, firme degli strumenti e scheda di
  convenienza si calcolano sulla ricetta espansa.
- **Un solo livello** (proposta): un blocco non contiene blocchi.
- **Fiducia.** Un blocco già provato dentro una capacità nuova non riduce le tracce che servono a quella
  capacità: la parte non provata è il collegamento tra i pezzi.
- **Eliminazione.** Eliminare un blocco in uso copia i suoi passi dentro le ricette che lo usavano: niente
  si rompe.
- **Un fallimento** dentro un blocco è contato sul blocco e sulla ricetta che lo conteneva.

Nell'elenco un blocco mostra «usato da» con le ricette, una ricetta mostra i blocchi che usa.

## Rischi

- Una correzione fatta per il fallimento di una ricetta può rompere le altre: per questo la versione è
  fissata e ogni ricetta adotta la nuova solo con i suoi test verdi.
- Troppi blocchi piccoli allungano la nota che offre le capacità al modello: sono offerti solo i candidati
  migliori della ricerca nell'indice, e il minimo è 2 passi.
- È gestione di dipendenze (versioni, adozioni, «usato da»): codice e GUI in più da tenere giusti.

## Quando

Dopo le ricette intere, come ultima fase. Quanto spesso i pezzi ricorrano tra compiti diversi non è
misurato: la fase 0 lo conta sulle tracce vere, e quel numero dice se i blocchi valgono il lavoro. Il
formato della ricetta riserva `use` dall'inizio, così non serve una conversione dopo.
