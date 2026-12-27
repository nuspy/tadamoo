# TaDaMoo in the Microsoft Store

The Store edition is an MSIX package. Microsoft signs it when it is published: no certificate is bought or kept. The setup on GitHub is a separate file and stays as it is.

## Making the package

```
.\compile_and_package.ps1 -NoEngine
.venv\Scripts\python.exe tools\windows\msix\make_msix.py --stage dist\stage-harness\TaDaMoo
```

The result is `dist\msix\TaDaMoo_<version>_x64.msix`. `--refresh` puts the committed program files over the ones of an older stage folder.

What differs from the ordinary setup (`tadamoo/edition.py`, `tools/windows/msix`):

- Python and its packages are inside, whole; nothing is installed at the first start. Voice, knowledge, avatar and the models are still installed with their buttons.
- No inference engine of our own: cloud providers, or a local server such as llama.cpp.
- No supervisor service and no driver, which a Store package cannot install; so no phone calls through the Bluetooth dongle.
- No dark web option, and the models whose refusals were removed are not in the list.
- What the program writes in its own folder (logs, configuration) is sent by Windows to the app's data (`installedLocationVirtualization`, Windows 10 2004 or later).

## The first time, in Partner Center

1. Open a free individual account at https://storedeveloper.microsoft.com with a Microsoft account; an identity check is asked.
2. In https://partner.microsoft.com/dashboard, Apps and games, New product, MSIX or PWA app: reserve the name TaDaMoo.
3. Product management, Product identity: copy Package/Identity/Name, Package/Identity/Publisher and PublisherDisplayName into `tools/windows/msix/identity.json`, and make the package again.
4. Start a submission and fill it with the texts below.

Each later version needs a higher number in `VERSION`: the Store refuses one it already has.

## Texts of the submission

**Category**: Productivity. **Price**: free. **Privacy policy**: https://github.com/nuspy/tadamoo/blob/master/docs/privacy-policy.md

**Generative AI**: yes, declare live generative AI content (policy 11.16). The way to report content is Help, "Report an answer or a problem".

**Description (English)**

> TaDaMoo is a personal AI assistant that works on your PC. It answers in a chat, reads and writes documents, searches the web, works through longer jobs step by step and can speak with you. Use a cloud AI provider with your own key, or a model server on your PC. Your conversations and documents are kept on your PC. TaDaMoo uses live generative AI: answers are made by AI models and can be wrong. An AI provider's key or a local model is needed; providers may charge for their service. Larger functions, such as voice and document search, are downloaded when you install them from the app.

**Descrizione (italiano)**

> TaDaMoo è un assistente personale AI che lavora sul tuo PC. Risponde in chat, legge e scrive documenti, cerca sul web, porta avanti lavori lunghi un passo alla volta e può parlare con te. Puoi usare un servizio AI in cloud con la tua chiave, oppure un server di modelli sul tuo PC. Le conversazioni e i documenti restano sul tuo PC. TaDaMoo usa l'intelligenza artificiale generativa: le risposte sono create da modelli AI e possono essere sbagliate. Serve la chiave di un servizio AI o un modello locale; i servizi possono essere a pagamento. Le funzioni più grandi, come la voce e la ricerca nei documenti, si scaricano quando le installi dall'app.

**Why runFullTrust** (Submission options, Restricted capabilities)

> TaDaMoo is a desktop (Win32/.NET) application that starts a local Python server and, at the person's request, works on the files and programs the person chooses. It needs the full trust of a desktop application for this. It does not ask for elevation and installs no driver or service.

**Notes for certification**

> At the first start a setup window opens; every step can be left as it is. To see an answer, add any OpenAI-compatible provider in Models, Providers, or a local model server. The app listens on 127.0.0.1 only unless the person turns on network access.

A test key for the reviewers is better given in these notes than nothing: make one with a low spending limit and withdraw it after the review.
