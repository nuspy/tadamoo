# 7. Cosa cambia e perché, domande per l'utente, come si farebbe

## 7.1 I cambiamenti principali e il loro motivo

1. **Ogni parametro in un posto solo.**
   - Gli 8 doppioni verificati e i 4 probabili hanno un posto unico (`04_differenze_reali.md` §4.10).
   - Gli altri posti mostrano il valore e un pulsante «Cambia in…».
   - Motivo: oggi chi cambia la porta nel Loader e poi in Rete non sa quale vale.
2. **Una pagina Permessi.**
   - Oggi la stessa domanda («cosa può fare senza chiedere?») ha sei risposte in sei posti, con sei aspetti diversi.
   - Diventa una tabella con una riga per canale.
   - Restano fuori il chip della conversazione aperta e la scelta del telefono.
3. **Al massimo due livelli.**
   - La terza barra di Voce/Avatar era l'unica in tutta l'app, e le sue schede non avevano lo stesso livello delle voci sopra: «Comune» e «Chat» non sono argomenti come «Generale» o «Rete».
   - La voce diventa una scheda principale con cinque sottoschede, come Modelli.
4. **Le aree con una scheda propria si tengono le loro impostazioni.**
   - Modelli: cartelle, modello predefinito, benchmark, motore.
   - Connettori: tutto ciò che si installa, si accende o si spegne.
   - Conoscenza, Contatti, Piani.
   - Motivo: si cerca per argomento. Chi è in Connettori e vuole spegnere una skill non deve sapere che c'è anche un albero in Impostazioni.
5. **Azioni e stati fuori da Impostazioni.** Riassumi un testo, Benchmark, il download di Admin, la VRAM prestata. Impostazioni resta il posto dove si sceglie come funziona qualcosa.
6. **Nomi che dicono cosa sono:**
   - «Cloud e privacy» con dentro solo il filtro del planner sparisce;
   - «Providers» resta solo ai modelli;
   - «Machine Default» non indica più due cose;
   - «Knowledge» viene tradotto;
   - «Lingua» diventa «Lingua dell'interfaccia».
7. **Da 15 a 10 voci in Impostazioni.** A 360 px la lista intera sta in una schermata.

**Cosa non cambia:**
- nessuna impostazione sparisce, tranne i doppioni e il bottone «Parametri di caricamento»;
- nessun valore salvato cambia: gli spostamenti sono solo di pagina;
- le chiamate al server restano le stesse.

## 7.2 Domande per l'utente (scelte di compromesso)

**Q1. Dove vanno le impostazioni della voce?**
- **A (consigliata):** nella scheda «Voce e avatar», con cinque sottoschede.
  - Pro: un solo posto per la voce, nessun terzo livello, lo stesso schema di Modelli.
  - Contro: cambia il piano del 21 novembre, che teneva la scheda Voce solo per provare.
- **B:** restano in Impostazioni, ma come tre voci normali senza barra interna: «Conversazione vocale», «Avatar e riunioni», «Telefonate».
  - Pro: la scheda Voce resta solo per provare.
  - Contro: Impostazioni passa da 10 a 12 voci, e la voce resta divisa fra due schede.

**Q2. Analisi del prompt e Ottimizza il prompt: dove sta l'unico controllo?** È un valore solo per tutto il PC.
- **Nella barra della Chat (consigliata).** Si vede dove agisce, e in Assistente resta una riga in sola lettura.
- **In Assistente.** La barra della Chat mostra solo lo stato.

**Q3. Telegram.** Il 21 novembre è stato scelto di metterlo sotto Voce/Avatar > Chat, insieme in futuro a WhatsApp e Viber. Lo dice il piano di quel giorno.
- Con la proposta A di Q1 la voce diventa una scheda sua, e Telegram, che non è voce, andrebbe in Impostazioni > Canali di messaggi, insieme alla riga di comando.
- Tenerlo con la voce o spostarlo?

**Q4. Due cose forse rimaste da prima.**
- La cartella «Documenti di riferimento (RAG e CAG)» in Memorie, accanto agli archivi della scheda Conoscenza.
- Il modello di embedding del servizio voce, con la stessa etichetta di quello della Conoscenza.

Si tengono, si spostano in Conoscenza o si tolgono? Prima di scegliere serve una verifica nel codice di chi li usa ancora. La posso fare io, se l'utente lo chiede.

**Q5. Il ragionamento predefinito del motore** (`server.reasoning-effort` nel Loader). Vale per le richieste che non dicono niente, per esempio quelle dei programmi esterni.
- Spostarlo nella riga «Motore locale» di Providers, accanto al ragionamento degli altri provider?
- O tenerlo nel Loader come parametro del motore?

**Q6. Riassumi un testo:** dove va?
- un comando della Chat (`/riassumi`);
- una voce di «Altro» nella barra della Chat;
- la scheda Conoscenza.

**Q7. La voce del lettore della Chat.** Oggi legge con la voce predefinita del servizio, senza scelta. Aggiungere una scelta sarebbe una funzione nuova.
- Usare la voce della personalità della conversazione?
- Lasciarla com'è?

**Q8. Cosa entra nella pagina Permessi.** La proposta contiene:
- i livelli per canale;
- le regole dei telefoni;
- le app MCP.

Restano invece con la loro funzione:
- l'approvazione delle telefonate;
- «consenti ai programmi di far entrare il bot» nelle riunioni;
- i pagamenti automatici del Portafoglio.

Va bene così, o la pagina Permessi deve raccogliere anche questi?

**Q9. Il nuovo nome del profilo di caricamento «Machine Default».** Proposta: «Profilo predefinito della macchina». Il preset di inferenza diventa «Valori di partenza delle conversazioni».

## 7.3 Come si farebbe (dopo le risposte, non ora)

Passi piccoli. Ognuno è un commit `area: cosa fa` su un branch proprio, e in master entra solo con il via dell'utente.

1. **Nomi e rimandi.** Si correggono i tre rimandi sbagliati, «Knowledge» non tradotto, «Machine Default» e «Providers» dei Connettori. Nessuno spostamento.
2. **Doppioni verificati** (D1-D8):
   - si toglie il controllo in più;
   - al suo posto va la riga in sola lettura con «Cambia in…».
3. **Pagina Permessi**: si spostano i controlli. Le chiamate al server non cambiano (`api/permission-level` e le altre).
4. **Connettori e Modelli** ricevono le loro sezioni da Impostazioni.
5. **Voce e avatar** (secondo Q1) e **Canali di messaggi** (secondo Q3).
6. **App Android e desktop**: stessi nomi del web.

**Prova di ogni passo sull'app vera dalla GUI**, come chiede la regola dell'utente:
- uno script unico apre ogni posto vecchio e nuovo, in sequenza nella stessa istanza;
- per ogni controllo cambia il valore e controlla che il server riceva la stessa chiamata con gli stessi parametri di prima;
- nei posti in sola lettura controlla che il valore mostrato sia quello appena salvato;
- a fine giro apre la pagina HTML di revisione, con le schermate a 360, 390 e 1280 px, per il giudizio della persona.

I test statici delle pagine (`serve/tests/test_*_page.py`) si aggiornano insieme a ogni spostamento.

Sforzo indicativo (**stima**):
- passo 1: mezza giornata;
- passi 2-3: 1-2 giorni;
- passi 4-5: 3-4 giorni;
- passo 6: 1 giorno;
- prove sulla GUI vera: mezza giornata per passo.
