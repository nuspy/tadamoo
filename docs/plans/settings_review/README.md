# Revisione dei menu di Impostazioni di TaDaMoo

Analisi e proposta, scritte il 2 dicembre 2026. Il codice non è stato toccato.
Tutto è letto nel codice del ramo master:
- la pagina web (`serve/web`);
- l'app Android (`mobile/lib/src`);
- l'app desktop (`tools/windows/desktop`).

## In breve

**Oggi:**
- Impostazioni ha **15 voci, 35 sezioni e circa 250 impostazioni** (**stima** contata a mano, ±15%).
- Altre impostazioni stanno nelle schede Modelli, Voce, Connettori, Conoscenza, Contatti, nella barra della Chat, nell'app Android e nell'app desktop.

**Doppioni:**
- **12 parametri** si impostano in più posti: 8 verificati nel codice, 4 probabili;
- **22 concetti** sono sparsi su parametri diversi senza una regola visibile. Il più evidente è il livello di permesso, in sei posti;
- **8 sezioni** stanno nel posto sbagliato: azioni o righe di solo stato dentro Impostazioni.

**La proposta:**
- Impostazioni scende a **10 voci senza terzi livelli**;
- la voce diventa una scheda «Voce e avatar» con cinque sottoschede;
- nasce una pagina **Permessi**;
- Connettori, Modelli, Conoscenza, Contatti e Piani si tengono le loro impostazioni.

## File

| File | Contenuto |
|---|---|
| `01_inventario_impostazioni_a.md` | Inventario: Generale, Inferenza, Modelli e capacità, Skill, Knowledge, Cloud e privacy, Telefoni, Rete |
| `01_inventario_impostazioni_b.md` | Inventario: Memorie, Personalità, Ricerca web, Voce/Avatar (6 schede), Benchmark, Admin, Portafoglio, conteggio |
| `02_inventario_altre_schede.md` | Modelli, scheda Voce, Connettori, Conoscenza, Contatti, barra della Chat, Android, desktop, rimandi già sbagliati |
| `03_doppioni.md` | I doppioni, con il parametro e ogni posto che lo imposta |
| `04_differenze_reali.md` | Dove più posti sono giusti (canale, dispositivo, portata) e dove no |
| `05_proposta_albero.md` | La regola, l'albero in Mermaid, lo stesso in parole, telefono e schermi stretti |
| `06_tabelle_spostamenti.md` | Posizione vecchia e posizione nuova, per ogni sezione |
| `07_motivi_domande.md` | Cosa cambia e perché, le 9 domande per l'utente, come si farebbe |

## Legenda

- **[V]**: verificato nel codice.
- **[P]**: probabile, non provato fino in fondo.
- **[I]**: da verificare.
- **stima**: ogni numero che non è un conteggio esatto.

## Il lavoro precedente

Il piano del 21 novembre (`~/.claude/plans/1-verifica-che-tutte-tender-moonbeam.md`) ha creato le sei schede interne di Voce/Avatar.
- Ha tolto il doppione di «Chi risponde» fra la scheda Voce e le Impostazioni.
- Ha messo Telegram sotto Voce/Avatar > Chat, per scelta dell'utente scritta in quel piano.

Questa proposta tiene i doppioni già tolti. Cambia invece la posizione della voce e quella di Telegram, e per questo le pone come domande (Q1 e Q3) invece di deciderle.
