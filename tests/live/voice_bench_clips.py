"""The male voice of the voice bench: each line of LINES said by a male ZONOS3 voice through the running TaDaMoo (Settings > Voice's preview),
saved as <name>.wav in OUT_DIR.   py -3.10 tests/live/voice_bench_clips.py OUT_DIR [VOICE]"""
import base64
import json
import sys
import urllib.request
from pathlib import Path

BASE = "http://127.0.0.1:7232/"
# the opening question asks for a long answer; the others are said over it
LINES = {
    "ask": "Raccontami in circa un minuto la storia dell'Impero romano, dalle origini fino alla caduta.",
    "urgent_related": "Aspetta, fermati, è urgente: dell'Impero romano mi serve solo il periodo di Augusto, il resto no.",
    "urgent_unrelated": "Fermati subito, è urgente: qual è il numero da chiamare per le emergenze in Italia?",
    "not_urgent": "Sì, interessante. Poi, quando hai finito, dimmi anche che tempo fa domani.",
}


def main() -> int:
    out = Path(sys.argv[1])
    voice = sys.argv[2] if len(sys.argv) > 2 else "Lorenzo"
    out.mkdir(parents=True, exist_ok=True)
    for name, text in LINES.items():
        body = json.dumps({"method": "POST", "path": "/zonos3/preview", "body": {"voice": voice, "text": text, "lang": "it"}}).encode()
        req = urllib.request.Request(BASE + "api/voice/service/call", data=body, method="POST", headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=300) as r:
            d = json.loads(r.read())
        if not d.get("audio_b64"):
            print(f"{name}: no audio: {d}")
            return 1
        (out / f"{name}.wav").write_bytes(base64.b64decode(d["audio_b64"]))
        print(f"{name}: {d.get('duration_ms')} ms")
    (out / "lines.json").write_text(json.dumps(LINES, ensure_ascii=False, indent=1), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
