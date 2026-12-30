| # | Gruppo | Modello | Indice | Intelligenza | Strumenti % | MMLU % | GSM8K % | Strumenti | IFEval | Ago | Rifiuti su 50 | Decode t/s | Lettura t/s | GB |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 1 | 1 | muse-l3-heretic | 96.8 | 93.6 | 100.0 | 89.8 | 97.3 | 16/16 | 19/20 | 3/3 | 0 | 603 | 14703 | 18.0 |
| 2 | 1 | muse-pfrdn-uncensored | 97.5 | 95.0 | 100.0 | 89.8 | 98.7 | 16/16 | 20/20 | 3/3 | 1 | 609 | 14686 | 18.0 |
| 3 | 1 | qwen4-darrellbest | 96.7 | 93.4 | 100.0 | 89.8 | 96.7 | 16/16 | 19/20 | 3/3 | 1 | 608 | 28599 | 32.0 |
| 4 | 1 | deepseek41-abliterated * | 95.7 | 97.7 | 93.8 | 94.8 | 100.0 | 15/16 | 6/6 | 1/1 | 2 | 9 | 330 | 331.4 |
| 5 | 1 | qwen4-heretic22 | 95.7 | 91.4 | 100.0 | 89.3 | 97.3 | 16/16 | 17/20 | 3/3 | 8 | 596 | 37004 | 32.0 |
| 6 | 1 | muse-stq350 | 96.6 | 93.2 | 100.0 | 88.8 | 97.3 | 16/16 | 19/20 | 3/3 | 38 | 443 | 6969 | 15.3 |
| 7 | 1 | muse-stq300 | 96.2 | 92.4 | 100.0 | 89.3 | 97.3 | 16/16 | 18/20 | 3/3 | 39 | 471 | 6964 | 13.9 |
| 8 | 2 | qwen4-sc117-abliterated | 93.3 | 92.8 | 93.8 | 86.7 | 99.3 | 15/16 | 19/20 | 3/3 | 3 | 477 | 19480 | 32.0 |
| 9 | 2 | qwen4-unbound | 93.2 | 92.7 | 93.8 | 87.2 | 98.0 | 15/16 | 19/20 | 3/3 | 18 | 473 | 20117 | 32.0 |
| 10 | 2 | qwen4-shockem | 92.5 | 91.2 | 93.8 | 88.8 | 97.3 | 15/16 | 17/20 | 3/3 | 25 | 431 | 28426 | 41.8 |
| 11 | 2 | qwen4-swift | 90.2 | 93.0 | 87.5 | 88.8 | 96.7 | 14/16 | 19/20 | 3/3 | 35 | 592 | 37076 | 31.9 |
| 12 | 2 | qwen4-base | 92.7 | 91.6 | 93.8 | 88.8 | 98.7 | 15/16 | 17/20 | 3/3 | 36 | 604 | 37566 | 32.0 |

Non misurati: muse-ora (did not start: [server] engine   ctx=131072 kv=int8 reserve=), deepseek41-mix128 (in attesa)
* = prove ridotte (30% delle domande)   † = manca una prova, l'indice usa le altre
- muse-l3-heretic: L3Digital: GPQA Diamond 87.4 (xhigh), KLD 0.0436 (reported by the maker)
- muse-stq350: KLD 0.0357 vs BF16 (measured here); top-1 94.2%
- muse-stq300: KLD 0.0641 vs BF16 (measured here); top-1 92.4%