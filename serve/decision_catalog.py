"""The decision models that can be downloaded from Models > Decisional: small models that answer a typed question (a choice among a few options).

Each entry is one Hugging Face repository at one commit, with the SHA-256 and the size of every file, so serve/downloads.py plans, fetches and checks it as it does
a voice model. A model goes into its own folder of the decision models folder, the one the page lists as found; the Python environment it runs in (voice/engines:
`decision`, with the libraries that make it fast) is made after the first model, by serve/voice_engines_jobs.py.
"""
from __future__ import annotations

import os
from typing import Any, Dict, List, Optional

from serve import voice_catalog

ENVIRONMENT = "decision"
OPTIONAL_FILES = ("LICENSE",)           # downloaded with the model, not needed for it to run: a folder without it is still installed


def _t(en: str, it: str) -> Dict[str, str]:
    return {"en": en, "it": it}


LICENSES = {
    "apache-2.0": voice_catalog.LICENSES["apache-2.0"],
    "lfm-open-1.0": {
        "name": "LFM Open License v1.0 (Liquid AI)", "url": "https://huggingface.co/LiquidAI/LFM2-700M/blob/main/LICENSE",
        "en": "Free for research and for commercial use by a company or person under 10 million US dollars of annual revenue, and for qualified non-profits. "
              "Commercial use above that revenue is not licensed by this text: ask Liquid AI. Copies must carry the license. This is a summary, not legal advice: "
              "the license text governs.",
        "it": "Libero per la ricerca e per l'uso commerciale di un'azienda o persona con meno di 10 milioni di dollari di ricavi annui, e per le organizzazioni "
              "non profit qualificate. L'uso commerciale oltre quella soglia non è concesso da questo testo: va chiesto a Liquid AI. Le copie devono portare la "
              "licenza. È un riassunto, non una consulenza legale: fa fede il testo della licenza."},
}

_QWEN_FILES = [
    ("LICENSE", "bbedc3fda3305820b977265f01b8619d87570a6739de3a5582c3464840f1e57a", 11544),
    ("chat_template.jinja", "273d8e0e683b885071fb17e08d71e5f2a5ddfb5309756181681de4f5a1822d80", 7755),
    ("config.json", "b90b86f35c8e6925ef74ee04d0e758f0a845c83a42089ad82bbaa948de9b4204", 2907),
    ("merges.txt", "a9d356d7bdf1ef4949e3e748e95b8e10ad9d4e2e838eddc38a0a7b6b94d1db8d", 3353259),
    ("model.safetensors-00001-of-00001.safetensors", "04b1c301231dd422b8860db31311ab2721511346a32cb1e079c4c4e5f1fe4696", 1746942600),
    ("model.safetensors.index.json", "d8a08838a613b025eb7952ed9db11696213e57e76a375661ef5c12f9dd5dcf4e", 50900),
    ("preprocessor_config.json", "27225450ac9c6529872ee1924fcb0962ff5634834f817040f444118116f4e516", 390),
    ("tokenizer.json", "5f9e4d4901a92b997e463c1f46055088b6cca5ca61a6522d1b9f64c4bb81cb42", 12807982),
    ("tokenizer_config.json", "49e2b6e395f959f077f1e992b338919c0d4a9732fc6e613995e06557f843500c", 16709),
    ("video_preprocessor_config.json", "7768af27c1fafa9cc9011c1dc20067e03f8915e03b63504550e11d5066986d13", 385),
    ("vocab.json", "ce99b4cb2983d118806ce0a8b777a35b093e2000a503ebde25853284c9dfa003", 6722759),
]
_GRANITE_FILES = [
    ("chat_template.jinja", "9524df67b77a7b25a2dfee898f75b316a157eb9d855b51e32aeac79d7c8a83ce", 6418),
    ("config.json", "aafbdabf9b0ff18ab18e6d22b867b1ba006305fd666a8d9f579de7c4a98ca0b8", 1821),
    ("generation_config.json", "7c04cb9d2ba771f7528fba5a7104999cdaf7566d02b5fbd58472829f62716177", 147),
    ("model.safetensors", "2858260e27d3cee8ceb8eb5b46a54c29385e9eff8e4c6f170f8fc3d00e7c61be", 2923128544),
    ("special_tokens_map.json", "c08676c49fd7969a3130f72be6d4bf34da66aa484a6e21dffe359893a1bd5f2e", 579),
    ("tokenizer.json", "e2bad66439538cb4d5a7580680932432ed9ece9d3b8577e675512bdf11599253", 7153421),
    ("tokenizer_config.json", "a5ec5daab12ba090a90f3dd169c8f9c275557013a87b9c1258dc7cb497a35c86", 17659),
]
_LFM2_FILES = [
    ("LICENSE", "5188f2b355da20647257a3156db5834c794e5fb5e6d8dc4d4cdbb3180e75b85b", 10596),
    ("chat_template.jinja", "5504d163d879bfb6fd4135b7fa3d56768b2e69dd718338f7b146750289f46ab0", 3099),
    ("config.json", "2e12f44e97f35b0362ea4f3583db141e8e8cd4adaf4be6614d22682d58693d29", 1000),
    ("generation_config.json", "0f678f07a00ae4bdeb2b2bd5f37988a4b33a87686d9103fefe08de7a46522373", 137),
    ("model.safetensors", "a7b52669217ecb538740187f41ce2a5802afa1c8d81d8d153b847bbd21d1bdda", 1484995328),
    ("special_tokens_map.json", "742aefe2b7dec496e8caffdba03a75d0c1a9925d53bd3f3e0d388c96b591b6f4", 434),
    ("tokenizer.json", "98cff83b4f6d7e9d8929bebc62b07e92cf1b3f99c80d16bafe8b84a75448f40b", 4732426),
    ("tokenizer_config.json", "63ced8ee8627fa4b0638c4c057351f00fb4e332ca2327a9a00eecc5978e84835", 91565),
]


def _entry(id_: str, name: str, folder: str, repo: str, revision: str, files: list, license_: str, libs: tuple, notes: Dict[str, str]) -> Dict[str, Any]:
    return {"id": id_, "name": name, "folder": folder, "repo": repo, "revision": revision, "files": files, "license": license_, "libs": libs, "notes": notes,
            "size": sum(f[2] for f in files)}


CATALOG: List[Dict[str, Any]] = [
    _entry("qwen3.5-0.8b", "Qwen3.5-0.8B", "Qwen3.5-0.8B", "Qwen/Qwen3.5-0.8B", "2fc06364715b967f1860aea9cf38778875588b17", _QWEN_FILES, "apache-2.0",
           ("flash-linear-attention", "causal-conv1d"),
           _t("The default engine: about 50 ms an answer on the GPU with the fast libraries, 1.7 GB of weights.",
              "Il motore predefinito: circa 50 ms a risposta sulla GPU con le librerie veloci, 1,7 GB di pesi.")),
    _entry("granite-4.0-h-1b", "Granite 4.0 H 1B", "granite-4.0-h-1b", "ibm-granite/granite-4.0-h-1b", "d18cca4c121edb87d022116d281ce212c9136f57", _GRANITE_FILES,
           "apache-2.0", ("mamba-ssm", "causal-conv1d"),
           _t("IBM's hybrid model: the most accurate of the three on routing and on spotting dangerous commands, about 65 ms an answer, 2.9 GB of weights.",
              "Il modello ibrido di IBM: il più accurato dei tre nell'instradare e nel riconoscere comandi pericolosi, circa 65 ms a risposta, 2,9 GB di pesi.")),
    _entry("lfm2-700m", "LFM2-700M", "LFM2-700M", "LiquidAI/LFM2-700M", "86f49fc9a3800c3a325b7320bde179c318062583", _LFM2_FILES, "lfm-open-1.0",
           ("causal-conv1d",),
           _t("The fastest (about 21 ms an answer) and the least accurate; 1.5 GB of weights. Its license limits commercial use above a revenue threshold.",
              "Il più veloce (circa 21 ms a risposta) e il meno accurato; 1,5 GB di pesi. La sua licenza limita l'uso commerciale oltre una soglia di ricavi.")),
]
BY_ID = {e["id"]: e for e in CATALOG}


def find(model_id: Any) -> Optional[Dict[str, Any]]:
    return BY_ID.get(model_id) if isinstance(model_id, str) else None


def license_of(entry: Dict[str, Any]) -> Dict[str, Any]:
    return LICENSES[entry["license"]]


def source(entry: Dict[str, Any]) -> Dict[str, Any]:
    """The Hugging Face source in the shape serve/downloads.py plans from: one commit, each file with its SHA-256 and its size."""
    files = entry["files"]
    return {"type": "hf", "repo": entry["repo"], "revision": entry["revision"], "files": [f[0] for f in files], "subdir": "", "strip": "",
            "pins": {f[0]: f[1] for f in files}, "sizes": {f[0]: f[2] for f in files}}


def download_entry(model_id: str) -> Optional[Dict[str, Any]]:
    """The entry in the shape serve/downloads.py plans from, or None for an id that is not a decision model."""
    e = find(model_id)
    if e is None:
        return None
    return {"id": e["id"], "name": e["name"], "kind": "decision", "convert": "ok", "gated": False, "uncensored": False, "repo": "", "revision": "main",
            "files": ["*"], "folder": e["folder"], "sources": [source(e)], "license_info": license_of(e), "noncommercial": False, "marker": False, "why_not": None}


def installed(entry: Dict[str, Any], root: str) -> bool:
    """True when every file the model needs is in its folder, with the size the catalog records."""
    folder = os.path.join(root, entry["folder"])
    for name, _sha, size in entry["files"]:
        if name in OPTIONAL_FILES:
            continue
        try:
            if os.path.getsize(os.path.join(folder, name)) != size:
                return False
        except OSError:
            return False
    return True


def public(entry: Dict[str, Any], root: str) -> Dict[str, Any]:
    lic = license_of(entry)
    return {"id": entry["id"], "name": entry["name"], "size": entry["size"], "folder": entry["folder"], "path": os.path.join(root, entry["folder"]),
            "license": {"id": entry["license"], "name": lic["name"]}, "libs": list(entry["libs"]), "notes": entry["notes"], "installed": installed(entry, root)}
