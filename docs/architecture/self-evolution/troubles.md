# I guai che il programma vede da solo

Un guaio è un'attività che non è andata a buon fine nonostante i tentativi: uno strumento che rifiuta lo stesso tipo di
chiamata tre volte di fila (due, se è lo schema a rifiutare gli argomenti), o un giro in tondo che nessun'altra strada ha
fermato. Le chiamate di shell e di codice sono escluse: i loro errori fanno parte del lavoro. Il riconoscimento è codice, senza modello.

## Dove va una lezione

Due posti: **globale** (vale per l'agente dovunque lavori: come si chiama uno strumento, quale strumento o quale browser va
con quel tipo di file o di pagina, un fatto di questo PC) e **locale** (resta con quella conversazione: un indirizzo che non
si apre, un file che non c'è, un accesso, il limite di un servizio). Lo decide `lessons.classify_scope`, a regole:

- un errore di situazione (rete, 401/403/404, file assente, permessi, accesso, quota) è locale;
- un errore d'uso (argomenti, tipo di file, schema, browser sbagliato) è globale, anche se nel testo compare un indirizzo;
- budget e riletture dopo una compattazione sono globali; i controlli di un progetto sono locali;
- nel dubbio è locale: in globale va solo ciò che ha valore globale.

Una lezione **dice come si risolve**: un candidato senza rimedio non viene tenuto. Il rimedio viene dalle coppie errore-poi-successo
oppure dal processo qui sotto.

## Il processo che cerca la soluzione

Finito il compito, in un filo a parte (`tadamoo/resolver.py`), per ogni guaio:

1. il limite è messo nell'elenco, segnato «trovato dal programma» (`source: harness`);
2. un modello laterale (la sessione tecnica) riceve i fatti e la definizione dello strumento e risponde con la causa
   (`usage`, `target`, `harness`, `unknown`), il perché, come risolvere e, se la conosce, una chiamata corretta;
3. la chiamata corretta è provata: controllata sullo schema e, se lo strumento legge soltanto, eseguita; se non si può provare
   si scrive che non lo è stata;
4. `usage` diventa una lezione globale, `target` una lezione della conversazione, ciascuna con il rimedio e fin dove è stato provato;
   il limite esce dall'elenco. `unknown` non lascia lezioni e il limite resta nell'elenco;
5. `harness` avvia lo studio del limite (`selfstudy.py`): l'autore scrive la correzione con il perché e il come migliora, il giudice
   la controlla, e la proposta aspetta te in Impostazioni > Memorie > Lezioni.

## Il richiamo

Quando una chiamata fallisce, insieme al risultato arrivano le lezioni su quello strumento (`LessonStore.for_tool`: globali e della
conversazione, prima le più vicine all'errore), una volta per guasto e per richiesta. Resta anche il richiamo per parole della richiesta.

## La correzione, solo con il tuo sì

Come per ogni capacità che si sviluppa da sé: nulla cambia finché non accetti. Accettando, la modifica va in un ramo della copia
`basalt-autodevelop` con i suoi test e il commit con le righe `Self-*`. Per i guasti trovati dal programma parte poi il rilascio locale
(`serve/self_study.start_local_release`, in un processo che sopravvive al riavvio del server); lo stato è in `local_release.json`.
Le capacità proposte da una conversazione restano nella catena finché non rilasci tu.

## L'interruttore

Acceso di default; spegnerlo è una scelta che resta in `self/limits-switch.json` (riavvio e altre conversazioni la leggono). Spento,
non nascono segnalazioni né processo di soluzione; le lezioni normali continuano.
