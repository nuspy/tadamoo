# Capacità apprese: cosa conviene imparare

Parte del piano in [index.md](index.md).

Un'azione riuscita e ripetuta non è per forza una buona ricetta. Alcune costano al modello quasi niente,
altre chiedono un ragionamento nuovo ogni volta, altre fanno danni se un valore è riconosciuto male. Questa
pagina dice come l'harness decide, **in codice e senza chiamare un modello**, cosa imparare.

## Quando si decide

`worth.py` calcola una **scheda di convenienza** per ogni firma di richiesta, dalla prima traccia, e la
ricalcola a ogni traccia nuova. La scheda viene prima della chiamata al modello che generalizza: per ciò
che non conviene non si spende nemmeno quella.

Un «no» chiaro alla prima traccia ferma anche la cattura: per quella firma restano solo i numeri (quante
volte è tornata, quanti turni è costata), non gli argomenti. Se i numeri cambiano, la cattura riprende.

## Cosa si misura

Il registratore di tracce tiene, oltre ai passi: quanti turni di modello è costato il compito, i token
scritti, i token di ragionamento quando il motore li distingue, la durata.

| Misura | Come si calcola | Cosa dice |
|---|---|---|
| turni risparmiati | mediana dei turni di modello nelle tracce, meno i turni con la ricetta: 1 con l'esecuzione diretta (il turno di chiusura), 2 con l'offerta al modello (scelta e chiusura) | il guadagno a ogni uso |
| ritorno | quante volte è tornata la firma, e in quanti giorni | se il guadagno si ripete |
| valori calcolati | valori negli argomenti dei passi utili che non sono fissi, non sono nelle parole della persona, non sono la copia di un risultato e non sono un'espressione nota | li ha prodotti il modello ragionando: una scelta da un elenco, un calcolo |
| testo scritto | argomenti di testo lungo che non vengono dalla richiesta | il lavoro è il contenuto (il corpo di un'email): una ricetta non lo sa scrivere |
| dispersione | quante sequenze di passi diverse per la stessa firma | la stessa frase chiede ogni volta decisioni diverse |
| parametri | quanti, e quanti di tipo aperto (testo, percorso, lista) | quanto è affidabile riconoscerli nella frase |
| bersaglio | per ogni passo che cambia qualcosa: se il valore che decide su cosa agisce viene da un parametro, e di che tipo | un valore riconosciuto male agisce sulla cosa sbagliata |
| reversibilità | classe di effetto dello strumento, `outward`, presenza di un checkpoint | quanto costa un errore |
| ragionamento tra i passi | mediana dei token di ragionamento | indizio debole: è mostrato, non decide |

Il numero dei parametri da solo non misura il pericolo: cinque parametri chiusi su uno strumento che legge
non fanno danni, un percorso libero su uno strumento che cancella sì. Il numero pesa sull'affidabilità del
riconoscimento; il pericolo viene da bersaglio e reversibilità.

Il codice non sa cosa significa un argomento, quindi il bersaglio lo riconosce dalla forma: un percorso o
una lista presi dalla frase dicono su cosa si agisce; e un passo che dalla frase prende solo valori liberi
(nessun numero, telefono, data, indirizzo) è guidato da quelli. Un testo libero accanto a un valore chiuso
(lo scopo di una telefonata accanto al numero) è contenuto, non bersaglio.

La complessità del ragionamento non si misura direttamente in codice. Gli indizi solidi sono tre (valori
calcolati, testo scritto, dispersione): dicono che il modello ha deciso qualcosa che una lista di passi non
può decidere.

## Il verdetto

Non un punteggio con pesi: i pesi sarebbero numeri inventati. Sono domande in ordine, ognuna su una misura;
la prima che dice no decide, e il motivo è scritto in parole nell'elenco.

| Verdetto | Significato |
|---|---|
| `no` | non si impara |
| `offer` | si impara, ma è solo offerta al modello (`run_learned`), mai eseguita da sola |
| `direct` | può arrivare all'esecuzione diretta |
| `wait` | i dati non bastano ancora |

1. **Risparmio.** Meno di 2 turni risparmiati con l'esecuzione diretta (proposta, regolabile): `no`, «al
   modello costa quasi lo stesso».
2. **Ragionamento.** Testo scritto in un passo utile, o sequenze di passi diverse in più di un terzo dei
   casi della stessa firma (proposta): `no`, «chiede un ragionamento nuovo ogni volta». Per i valori
   calcolati la generalizzazione può ancora trovare un'origine
   ([generalizzazione-e-ricerca.md](generalizzazione-e-ricerca.md), punto 4); se non la trova, `no`.
3. **Pericolo.** Un passo irreversibile o verso l'esterno, senza checkpoint, il cui bersaglio viene da un
   parametro di tipo aperto: mai `direct`.
4. **Parametri.** Più di 4, o più di uno di tipo aperto (proposta): mai `direct`.
5. Ciò che non può essere `direct` è `offer` se l'offerta risparmia almeno 1 turno, altrimenti `no`.
6. Il resto è `direct`.

Due esempi:

- «Cancella i file più vecchi nella cartella X». Una chiamata e la risposta: 2 turni, se ne risparmia 1,
  `no` al punto 1. Se costasse più turni (elenco, scelta, cancellazione) i file scelti sarebbero valori
  calcolati, e la cartella un parametro aperto che decide cosa viene cancellato: `no`, o al più `offer`.
- «Chiama il 333…». Tre turni (chiamata, stato, risposta), se ne risparmiano 2; un solo parametro, di tipo
  chiuso: `direct`.

## Il modello può solo togliere

La risposta della generalizzazione ha un campo in più: «richiede giudizio a ogni uso», con il motivo. Porta
il verdetto a `no`. Non lo alza mai: nessuna chiamata in più, e il modello non decide cosa imparare.

## La persona decide comunque

L'elenco ha una parte «Non apprese»: la richiesta, le misure, il motivo del `no`. Da lì «Impara lo stesso»,
scegliendo il livello (`offer` o `direct`); il rischio è detto una volta, in una riga. Allo stesso modo la
persona può abbassare un verdetto.

## Dopo l'attivazione: i fatti al posto della stima

Per ogni uso `runs.jsonl` tiene i token e la durata del turno di chiusura, e se il modello ha dovuto
aggiungere o rifare passi ([revisione-e-giudizio.md](revisione-e-giudizio.md)). Sugli ultimi 10 usi
(proposta) il risparmio vero sostituisce quello stimato nella scheda. Se scende sotto la soglia la capacità
è segnata «non conviene più» nell'elenco, con i numeri; sospenderla lo decide la persona.

## Cosa non si sa

Le soglie (2 turni, 4 parametri, un terzo) sono proposte senza misure. La fase 0 calcola la scheda sulle
conversazioni vere senza usarla, per vedere come si distribuiscono i numeri prima di fissarle.
