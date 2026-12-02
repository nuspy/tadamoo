# 8. Le risposte dell'utente (2 dicembre 2026)

Queste risposte sono decisioni dell'utente e valgono sul resto della proposta.

1. **Voce:** una scheda «Voce e avatar» con cinque sottoschede (Prova, Conversazione vocale, Avatar, Riunioni, Telefonate). Proposta A accettata.
2. **Analisi e ottimizzazione del prompt:** il controllo unico sta nella barra della Chat. In Assistente resta una riga in sola lettura.
3. **Telegram:** va in un canale proprio delle chat web, con una scheda propria (al posto di Voce/Avatar > Chat). WhatsApp e Viber, quando ci saranno, andranno accanto.
4. **Documenti di riferimento in Memorie ed embedding del servizio voce:** da verificare chi li usa ancora, ma solo dopo che Code Mode è finito. Code Mode deve dare un'interfaccia sola per Memorie, Skill, MCP, Plugin e Mod.
5. **Ragionamento predefinito del motore:**
   - per i modelli locali (Basalt, Strata, server LM) il livello si sceglie nel Loader, dove si caricano, perché è lì che vengono lanciati;
   - per i fornitori in cloud si sceglie in Providers, perché non si lanciano qui;
   - i fornitori locali in Providers non hanno il livello di ragionamento: lo prendono da dove si caricano.
6. **Riassumi un testo:** nessuna risposta. Resta dov'è finché l'utente non sceglie.
7. **Voce del lettore delle risposte nella Chat:** usa una voce predefinita, che però deve potersi impostare.
8. **Pagina Permessi:** la proposta va bene (livelli per canale, regole dei telefoni, app MCP).
9. **Nome:** «Machine Default» resta il nome del profilo predefinito della macchina, com'è ora. Il preset di inferenza va chiamato in un altro modo, perché il nome non indichi due cose.

L'utente ha chiesto anche di controllare che nessuna impostazione vada persa nello spostamento: dopo ogni passo l'inventario dei file 01 e 02 si confronta con la pagina nuova.
