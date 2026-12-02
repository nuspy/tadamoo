# 6. Tabelle: posizione vecchia e posizione nuova

«Resta» vuol dire stesso posto, al massimo con un nome più chiaro.

## 6.1 Le sezioni di Impostazioni

| Oggi | Proposta | Perché |
|---|---|---|
| Generale > Lingua | Generale > Lingua dell'interfaccia | Resta. Il nome dice la portata (4.8). |
| Generale > Dimensione dell'interfaccia | Resta | |
| Generale > Controlli prima che una risposta finisca | Assistente | È il modo di lavorare dell'assistente. |
| Generale > Riga di comando | Canali di messaggi > Riga di comando. Il livello va in Permessi. | È un canale. |
| Generale > Impostazioni di inferenza: il Machine Default | Assistente > Valori di partenza delle conversazioni | Era in Generale invece che in Inferenza. Il nome nuovo evita lo scambio con il profilo di caricamento (D30). |
| Generale > VRAM prestata | Monitor > VRAM Explorer, in sola lettura | È uno stato. |
| Generale > Lavori pesanti | Sistema > Lavori pesanti | |
| Generale > Immagini e video (stato) | Dentro Sistema > Lavori pesanti, come riga di stato | Stesso argomento. |
| Generale > Dove si tengono le conversazioni | Resta | |
| Generale > Memoria e avvio: RAM e paging | Sistema | Risorse della macchina. |
| Generale > Memoria e avvio: configurazione guidata | Resta in Generale | |
| Inferenza > Analisi del prompt e Ottimizza | Barra della Chat **oppure** Assistente (Q2) | D2, D3 |
| Inferenza > Domande e suggerimenti | Assistente | |
| Inferenza > Sessione tecnica: cosa la usa | Assistente | |
| Inferenza > Controllo della lingua | Assistente | |
| Inferenza > Riassumi un testo | Esce da Impostazioni: comando o pulsante della Chat (Q6) | È un'azione. |
| Modelli e capacità > Parametri di caricamento | Si toglie | Era solo un bottone verso il Loader. |
| Modelli e capacità > Cartelle e modello predefinito | Modelli > Qwen Loader > «Modelli su questo PC» | D7, D9 |
| Modelli e capacità > Capacità (albero, OAuth) | Connettori, nella sottoscheda del tipo | D4 |
| Modelli e capacità > Analisi visiva | Modelli > Providers > «Quale provider fa ogni funzione» | D17, D19 |
| Modelli e capacità > Cartelle di skill | Connettori > Fonti e ricerca online | Sono fonti di skill. |
| Modelli e capacità > App MCP | Connettori > App MCP. La regola sulle chiamate va in Permessi. | D21 |
| Modelli e capacità > Cerca online, richieste, installati | Connettori > Fonti e ricerca online | D22, D5 |
| Modelli e capacità > Importati | Connettori > Importati. I piani importati restano anche nel pulsante della scheda Piani. | |
| Skill | Connettori > Skill. `/install-skill` apre lo stesso componente. | D20 |
| Knowledge > Impostazioni generali | Conoscenza > Impostazioni generali | Regola 5.1-1. Corregge anche il nome non tradotto. |
| Cloud e privacy > Filtro nel cloud | Piani > Filtro nel cloud degli eventi. La chiave di Jev resta solo in Providers. | È del planner. D12 |
| Telefoni > Tailscale, consenti, ascolto, chiavi | Rete e accesso > Accesso dai telefoni | Accesso al server (4.9). |
| Telefoni > Cosa può avviare un telefono | Permessi | D13 |
| Rete | Rete e accesso > Ascolto del server, con l'unica porta | D1 |
| Memorie > Memorie | Memorie > Su di te | Resta. |
| Memorie > Note di progetto e wiki | Resta | |
| Memorie > Documenti di riferimento (RAG e CAG) | Conoscenza, oppure si toglie (Q4) | D26 |
| Memorie > Lezioni | Resta | |
| Personalità | Resta, ed è l'unico posto della voce e dell'avatar | D6 |
| Ricerca web | Resta | |
| Voce/Avatar > Comune: chi risponde, personalità, frase, tasti, archivi | Voce e avatar > Conversazione vocale | 5.1-1 e 5.1-4 |
| Voce/Avatar > Comune: livello della voce | Permessi | D13 |
| Voce/Avatar > Voce: interruzioni, lingua parlata, dettatura | Voce e avatar > Conversazione vocale | |
| Voce/Avatar > Voce: modelli vocali di supporto e cartella | Modelli > Servizi vocali | Tutti i modelli vocali in un posto. |
| Voce/Avatar > Voce: importa da callAPIcall | Personalità | Crea personalità e voci. |
| Voce/Avatar > Telefono | Voce e avatar > Telefonate. La rubrica va in Contatti. | D23 |
| Voce/Avatar > Avatar | Voce e avatar > Avatar | |
| Voce/Avatar > Riunioni | Voce e avatar > Riunioni. L'uscita privata va in Conversazione vocale. | D24 |
| Voce/Avatar > Chat (Telegram) | Canali di messaggi > Telegram (Q3). Il livello va in Permessi. | |
| Benchmark | Modelli > Benchmark | Misura il modello caricato. |
| Admin > Riavvia il server o il servizio voce | Sistema > Riavvii | |
| Admin > Modelli (download) | Si toglie | D8 |
| Admin > Basalt (motore acceso o spento) | Modelli > Qwen Loader | D29 |
| Portafoglio | Resta | |

## 6.2 Le schede fuori da Impostazioni

| Oggi | Proposta | Perché |
|---|---|---|
| Scheda Voce: Provalo, Ultimo scambio, Servizio | Voce e avatar > Prova | |
| Scheda Voce: Avatar (elenco, crea, prepara, addestra) | Voce e avatar > Avatar | |
| Scheda Voce: Avatar > «Usalo» con una personalità | Si toglie. L'avatar mostra la personalità che lo usa e un pulsante «Apri la personalità». | D6 |
| Scheda Voce: Riunioni (entra, pianifica, verbali, copilota) | Voce e avatar > Riunioni | |
| Scheda Voce: Riunioni > collega il calendario | Voce e avatar > Riunioni > Impostazioni delle riunioni | Sta accanto a «entra da solo nelle riunioni pianificate». |
| Qwen Loader > `server.port` | Sola lettura con «Cambia in Rete e accesso» | D1 |
| Qwen Loader > lunghezza impostata a mano | Modelli > Providers, riga «Motore locale» | D15 |
| Qwen Loader > `server.reasoning-effort` | Modelli > Providers, riga «Motore locale», oppure resta (Q5) | D14 |
| Qwen Loader > segreto per le modifiche | Rete e accesso > Segreto per le modifiche | D28 |
| Qwen Loader > «Ripristina Machine Default» | Resta. Il nome diventa «Profilo predefinito della macchina», insieme al menu desktop. | D30 |
| Connettori > «Providers» | Connettori > Fonti e ricerca online | D22: la parola «Providers» resta solo ai modelli. |
| Contatti | Riceve i numeri della rubrica delle telefonate | D23 |
| Piani | Riceve il filtro nel cloud degli eventi | |
| Barra della Chat | Resta, tranne analisi e ottimizzazione del prompt (Q2) | |

## 6.3 App Android e app desktop

| Oggi | Proposta |
|---|---|
| Android > Opzioni della conversazione (analisi del prompt, ottimizza, sessione tecnica) | Restano: stesso valore, altro dispositivo (4.6). I nomi diventano quelli della pagina web. |
| Android > Capacità | Resta, con il nome «Connettori» come sul web. |
| Android > Modalità delle nuove conversazioni | Resta. Il massimo si sceglie in Permessi sul PC. |
| Android > Voce, lingua, avatar del telefono | Restano, perché sono del telefono. |
| Desktop > finestra di avvio (modello, profilo, VRAM, porta, cartelle, predefinito) | Restano, perché vengono prima che il server parta. Scrivono la stessa configurazione del posto unico sul web: **[P]**, da verificare. |
| Desktop > menu «carica il Machine Default all'avvio» | Resta, con il nome «Profilo predefinito della macchina». |

## 6.4 Rimandi da aggiornare

Ogni testo «Impostazioni > …» o «Settings > …» va cambiato insieme allo spostamento. Riguarda:
- `i18n.js`, nelle due lingue;
- i commenti in testa agli script;
- la palette (`shell.js`);
- i test statici delle pagine in `serve/tests/test_*_page.py`.

Tre rimandi sono già sbagliati oggi (`02_inventario_altre_schede.md`, ultima sezione).
