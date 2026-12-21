"""One small language model in a process of its own, for the decision engines (tadamoo/decision/runtime.py starts it in the `decision` environment).

It reads one JSON object per line from stdin and answers one per line on stdout:

    {"op": "load", "path": "E:/Modelli/decision/LFM2-700M", "device": "cuda"}   -> {"ok": true, "load_s": 2.1, "vram_mb": 1480, "params_m": 742}
    {"op": "score", "messages": [...], "letters": ["A", "B"]}                    -> {"ok": true, "probs": {"A": 0.93, "B": 0.07}, "ms": 31.2}
    {"op": "quit"}

A score is one forward pass: the probability of each letter as the first token of the answer, normalised over the letters asked.
The weights are bf16 on the GPU and fp32 on the CPU. Everything the libraries print goes to stderr, so stdout carries only the answers.
"""
import json
import sys
import time

REPLY = sys.stdout
sys.stdout = sys.stderr


def say(obj):
    REPLY.write(json.dumps(obj) + "\n")
    REPLY.flush()


class Model:
    def __init__(self):
        self.model = self.tok = None
        self.device = "cpu"

    def load(self, path, device):
        import torch
        from transformers import AutoModelForCausalLM, AutoTokenizer
        started = time.time()
        if device == "cuda" and not torch.cuda.is_available():
            device = "cpu"
        self.device = device
        self.tok = AutoTokenizer.from_pretrained(path)
        self.model = AutoModelForCausalLM.from_pretrained(path, dtype=torch.bfloat16 if device == "cuda" else torch.float32).to(device).eval()
        warm = [{"role": "user", "content": "Is it a greeting? A = yes. B = no.\nText: hello there\nAnswer with one letter, A or B."}]
        for _ in range(2):
            self.score(warm, ["A", "B"])                        # the first passes compile the GPU kernels: the first real question should not pay for it
        params = sum(p.numel() for p in self.model.parameters())
        vram = torch.cuda.memory_allocated() / 1e6 if device == "cuda" else 0
        return {"ok": True, "load_s": round(time.time() - started, 2), "vram_mb": round(vram), "params_m": round(params / 1e6), "device": device}

    def prompt(self, messages):
        try:
            return self.tok.apply_chat_template(messages, tokenize=False, add_generation_prompt=True, enable_thinking=False)
        except Exception:
            return "\n".join(m["content"] for m in messages) + "\nAnswer:"

    def letter_ids(self, letters):
        out = {}
        for letter in letters:
            ids = set()
            for variant in (letter, " " + letter):
                tokens = self.tok.encode(variant, add_special_tokens=False)
                if tokens:
                    ids.add(tokens[-1] if len(tokens) == 1 else tokens[0])
            out[letter] = sorted(ids)
        return out

    def score(self, messages, letters):
        import torch
        started = time.time()
        enc = self.tok(self.prompt(messages), return_tensors="pt", add_special_tokens=False)
        enc = {k: v.to(self.model.device) for k, v in enc.items()}
        with torch.no_grad():
            logits = self.model(**enc).logits[0, -1].float()
        logp = torch.log_softmax(logits, -1)
        ids = self.letter_ids(letters)
        raw = torch.stack([torch.logsumexp(logp[ids[letter]], 0) for letter in letters])
        probs = torch.softmax(raw, 0).tolist()
        return {"ok": True, "probs": {letter: round(p, 6) for letter, p in zip(letters, probs)}, "ms": round((time.time() - started) * 1000, 1)}


def main():
    model = Model()
    for line in sys.stdin:
        try:
            req = json.loads(line)
            op = req.get("op")
            if op == "quit":
                say({"ok": True})
                return
            if op == "load":
                say(model.load(req["path"], req.get("device") or "cuda"))
            elif op == "score":
                say(model.score(req["messages"], req["letters"]))
            else:
                say({"ok": False, "error": f"unknown op {op!r}"})
        except Exception as exc:
            say({"ok": False, "error": f"{type(exc).__name__}: {exc}"[:400]})


if __name__ == "__main__":
    main()
