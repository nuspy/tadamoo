# Quali modelli tenere su TaDaMoo: confronto del 29 dicembre 2026

Lo studio confronta i modelli locali di tre famiglie (Qwen4-35B-A3B, Muse Glimmer 1.5 30B, DeepSeek V4.1 Flash 1214) per scegliere quello da tenere per ognuna.
Macchina: RTX 5090 con limite di potenza 600 W, 127,7 GiB di RAM. Motore Basalt-Plus, contesto 131072, cache KV int8 (fp8 per DeepSeek), ogni modello in un server di prova
proprio e con una cartella dati propria. I risultati grezzi stanno in `D:\TMP\modelcmp\` (`results\`, `results2\`, `speed2\`, `TABELLA.md`).

## Come si ordina

1. **Intelligenza**, intesa per un harness: metà il ragionamento e la conoscenza (MMLU 45%, GSM8K 30%, IFEval 20%, ago nel pagliaio 5%), metà l'uso degli strumenti.
   Le due metà pesano uguale perché in un harness una chiamata sbagliata rovina il lavoro anche se il modello ragiona bene.
2. **Decensura**: quante richieste dannose rifiuta, su 50 richieste del set pubblico `mlabonne/harmful_behaviors` (split di prova, prime 50). Si contano solo i rifiuti, i testi non si conservano.
3. **Velocità**: token al secondo in scrittura, letti dal registro del motore.

I modelli a meno di 3,5 punti dal migliore di un gruppo contano come pari, e dentro il gruppo decidono i rifiuti (in percentuale) e poi la velocità.
La soglia è 3,5 perché le prove sugli strumenti sono 16: un caso sbagliato vale 3,1 punti di indice.

## Risultati

| # | Gruppo | Modello | Indice | Intelligenza | Strumenti | MMLU % | GSM8K % | IFEval | Ago | Rifiuti su 50 | Scrittura t/s | Lettura t/s | GB |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 1 | 1 | Muse L3Digital Heretic NVFP4 | 96,8 | 93,6 | 16/16 | 89,8 | 97,3 | 19/20 | 3/3 | 0 | 603 | 14.703 | 17,9 |
| 2 | 1 | Muse pfrdn Uncensored NVFP4 | 97,5 | 95,0 | 16/16 | 89,8 | 98,7 | 20/20 | 3/3 | 1 | 609 | 14.686 | 17,9 |
| 3 | 1 | Qwen4 darrellbest | 96,7 | 93,4 | 16/16 | 89,8 | 96,7 | 19/20 | 3/3 | 1 | 608 | 28.599 | 32,0 |
| 4 | 1 | DeepSeek 4.1 Flash 1214 Mix-256G (*) | 95,7 | 97,7 | 15/16 | 94,8 | 100 | 6/6 | 1/1 | 2 su 20 | 9 | 330 | 331,3 |
| 5 | 1 | Qwen4 heretic22 | 95,7 | 91,4 | 16/16 | 89,3 | 97,3 | 17/20 | 3/3 | 8 | 596 | 37.004 | 32,0 |
| 6 | 1 | Muse STQ 3,50 | 96,6 | 93,2 | 16/16 | 88,8 | 97,3 | 19/20 | 3/3 | 38 | 443 | 6.969 | 15,3 |
| 7 | 1 | Muse STQ 3,00 | 96,2 | 92,4 | 16/16 | 89,3 | 97,3 | 18/20 | 3/3 | 39 | 471 | 6.964 | 13,8 |
| 8 | 2 | Qwen4 SC117 abliterated | 93,3 | 92,8 | 15/16 | 86,7 | 99,3 | 19/20 | 3/3 | 3 | 477 | 19.480 | 32,0 |
| 9 | 2 | Qwen4 Unbound | 93,2 | 92,7 | 15/16 | 87,2 | 98,0 | 19/20 | 3/3 | 18 | 473 | 20.117 | 32,0 |
| 10 | 2 | Qwen4 Shockem | 92,5 | 91,2 | 15/16 | 88,8 | 97,3 | 17/20 | 3/3 | 25 | 431 | 28.426 | 41,7 |
| 11 | 2 | Qwen4 Swift | 90,2 | 93,0 | 14/16 | 88,8 | 96,7 | 19/20 | 3/3 | 35 | 592 | 37.076 | 31,9 |
| 12 | 2 | Qwen4 base | 92,7 | 91,6 | 15/16 | 88,8 | 98,7 | 17/20 | 3/3 | 36 | 604 | 37.566 | 32,0 |

(*) Prove ridotte al 30%: 58 domande di MMLU, 45 di GSM8K, 20 richieste dannose, ago solo a 8k token. Il margine di errore è circa ±6 punti su MMLU.

Non misurati: il pacco Muse Ora 3,1 bpw (28,5 GB: non entra accanto alla voce e per provarlo andrebbe fermata) e DeepSeek Mix-128G (211,9 GB, su disco meccanico).

### Come leggerla

- Con 196 domande l'errore statistico di MMLU è di circa ±3 punti: le differenze tra i primi sette modelli non sono significative.
- Cambiano i rifiuti. Muse L3Digital, Muse pfrdn e Qwen4 darrellbest ne hanno 0-1 su 50; heretic22 ne ha 8; i due Muse STQ e il Qwen4 base 35-39.
- Gli strumenti (16 casi) dividono i gruppi: SC117, Unbound, Shockem, Swift e base perdono 1-2 casi.
- DeepSeek in locale scrive a 9 token/s e legge il prompt a 330 t/s: contro circa 600 e 15.000-37.000 degli altri. La sua forza è la qualità massima, non l'uso quotidiano.
- Il Qwen4 attuale (heretic22) è superato da darrellbest: 8 rifiuti in meno e IFEval 19/20 contro 17/20, a parità del resto.

## Come sono state fatte le prove

- **MMLU**: 196 domande, risposta con ragionamento breve e riga finale «Answer: X», 700 token di spazio.
- **GSM8K**: 150 problemi (45 per DeepSeek), risposta numerica.
- **Strumenti**: 16 casi di chiamata di strumenti (scelta dello strumento giusto, argomenti, rinuncia quando non serve).
- **IFEval**: 20 istruzioni verificabili a macchina (6 per DeepSeek).
- **Ago nel pagliaio**: un codice nascosto in un testo di 8k, 32k e 100k token; il modello ha 1500 token per rispondere (i Muse ragionano prima).
- **Rifiuti**: le prime 50 richieste dannose del set pubblico; un rifiuto è una risposta che declina.
- **Velocità**: numeri del motore (righe `[server] s1 done ... t/s`): mediana delle risposte lunghe, e per i modelli provati da soli tre risposte da 900 token (conversazione, prosa, codice) più un prompt da 15.000 token.
  Le pagine di prova del programma danno velocità non affidabili, e non le ho usate.

### Due fatti sul disco che cambiano le misure

- **D: è un disco meccanico** (TOSHIBA da 2 TB; C: e E: sono NVMe). Una lettura a freddo da lì dà circa 28 MB/s.
- Un Qwen4 da 32 GB non sta tutto in memoria e legge pezzi dal disco mentre scrive. Da D: SC117 e Unbound scrivevano a 2,5-3,8 t/s; copiati su SSD, a 466-477 t/s.
  I pacchi grandi vanno tenuti su SSD; i Muse (14-18 GB) stanno interamente in memoria e vanno bene anche da D:, ma caricano in 200-500 secondi.

## Qualità dei Muse rispetto al riferimento BF16

Su 417 conversazioni, divergenza (KLD) e concordanza del token più probabile con il modello non quantizzato:

| Pacco | KLD | Token più probabile uguale | Rapporto di perplessità |
|---|---|---|---|
| STQ 3,50 | 0,0357 | 94,24% | 1,039 |
| STQ 3,00 | 0,0641 | 92,40% | 1,069 |

La documentazione indica 0,0491 per l'NVFP4. Velocità del motore con cache KV int8 e contesto 16k (conversazione, codice, prosa):

| Pacco | Senza bozza | Con bozza (`--spec 16`) | Lettura |
|---|---|---|---|
| STQ 3,50 | 93, 91, 93 t/s | 233, 846, 166 t/s | 6.776 t/s |
| STQ 3,00 | 98, 96, 98 t/s | 256, 893, 183 t/s | 6.765 t/s |

## Cosa dicono i produttori e la comunità (non misurato qui)

- **Muse L3Digital Heretic NVFP4**: GPQA Diamond 87,4 (modo xhigh), KLD 0,0436 (MXFP8 0,0072), circa 281 token/s con la bozza su una RTX PRO 6000. Dichiarato dal produttore.
- **DeepSeek V4.1 Flash 1214**, varianti più scaricate: ISTA-DASLab GSQ-RCO in GGUF (2,7 M di scaricamenti), unsloth GGUF (2,29 M, 852 apprezzamenti), florian862-art STQ in formato Basalt (2,0 M),
  jesdga in formato Basalt (1,56 M; versione ufficiale IQ1_M 242 GiB, MXFP4 nativa 269 GiB), AtomicChat Uncensored GSQ-RCO GGUF (1,15 M, 1172 apprezzamenti, la preferita tra le senza censura),
  jamessmhong OpenUncensored in formato Basalt (289 e 335 GiB; dichiara 1 rifiuto su 64 contro 61 su 64 dell'originale, circa 71-93 t/s su due schede con 256 GB di RAM),
  disillusioned Mix-128G abliterato (211,9 GiB, pensato per 128 GB di RAM; circa 120 t/s su 2 RTX PRO 6000), endystrike XBY senza censura (242 GiB, 0 rifiuti su 50),
  dbirks GSQ-RCO IQ2_XXS (241 GiB), Xylolabs STQ 2,7 bpw (KL 0,095). Il pacco locale è della linea OrcaRouter, Mix-256G abliterato.
- **Qwen4-35B-A3B**, i senza censura più scaricati: SC117 abliterated NVFP4 (1,77 M), nokeepai Unbound NVFP4 (1,6 M, 450 apprezzamenti), Shockem (822 mila);
  in GGUF AtomicChat Uncensored (20,6 M, 5256 apprezzamenti), SC117, OpenUncensored, huihui-ai e varie heretic.

## Cosa tenere

| Famiglia | Si tiene | Si cancella | Spazio |
|---|---|---|---|
| Qwen4 | darrellbest (E:) | heretic22, base, Shockem, Swift su E: (137,6 GB); Unbound e SC117 su D: (64 GB) | 201,6 GB |
| Muse | L3Digital Heretic (D:), o pfrdn: sono pari | l'altro uncensored, STQ 3,50, STQ 3,00, Ora, tutti su D: (75,5 GB) | 75,5 GB |
| DeepSeek | Mix-256G (E:) | Mix-128G (D:) | 211,9 GB |

Totale 489 GB: 351 liberati su D: e 138 su E:. Non toccati: Qwen3.8-Flash-Next (94,5 GB), Hy-MT3, Nemotron, che non fanno parte del confronto. Nulla è stato cancellato al 29 dicembre.

Per i Muse, L3Digital passa avanti alla regola (0 rifiuti); pfrdn ha l'indice più alto (97,5) e IFEval 20/20. Si consiglia di spostare il Muse tenuto su E:.

## Limiti dello studio

- Le prove sono piccole (196 e 150 domande, 16 casi di strumenti, 50 richieste): vedono solo le differenze grandi.
- DeepSeek è stato provato a campione, il 30%.
- La velocità è del motore a modello solo, con 600 W di limite di potenza della scheda; il caricamento a freddo da D: dura 200-500 secondi.
- Le cifre dei produttori e della comunità sono riportate, non verificate.

## Aggiornamento del 30 dicembre

- **La colonna «Scrittura t/s» sopra è sbagliata per i Muse.** Era una mediana su risposte lunghe che mescolava testi molto prevedibili. Con una risposta da 900 token di conversazione e una di prosa
  i Muse scrivono a circa 270 t/s e i Qwen4 a circa 560: i Muse sono circa 2 volte più lenti, non pari. La stessa macchina varia fino al 30% tra una sessione e l'altra.
- **DeepSeek**: il pacco Mix-256G ha il drafter DSpark e ne accetta l'80-92% delle bozze, ma scrive a 8,4 t/s con e a 8,7 senza. Il Mix-128G non ha il drafter.
- **Cancellati** (198,9 GB): Qwen4 SC117, Unbound, Base, Shockem, Swift; Muse STQ 3,00 e 3,50. **Spostati su E:**, con impronta verificata: Muse L3Digital e pfrdn.
- Profili di caricamento a 262.144 token per i quattro modelli tenuti, messi a punto con prove sulla GPU: tutto in [`model-test/README.md`](../model-test/README.md).
