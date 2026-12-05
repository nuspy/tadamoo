"""The check of a `constraints` task (night N3): python constraints_check.py SPEC.json, run in the workspace where the model wrote answer.txt. The spec is a list of
{"kind": ..., ...} constraints; exit 0 when every one holds, 1 with the ones that do not. The rules are the plain, checkable kind (counts, words, case, format, the end of the text)."""
import json
import re
import sys
from pathlib import Path


def words(t):
    return re.findall(r"[^\W_]+(?:['’-][^\W_]+)*", t, re.UNICODE)


def sentences(t):
    return [s for s in re.split(r"(?<=[.!?])\s+", t.strip()) if s.strip()]


def whole(t, w):
    return re.search(r"(?<![^\W_])" + re.escape(w) + r"(?![^\W_])", t, re.I | re.U) is not None


def holds(c, t):
    k = c["kind"]
    if k == "words_min":
        return len(words(t)) >= c["n"]
    if k == "words_max":
        return len(words(t)) <= c["n"]
    if k == "sentences_min":
        return len(sentences(t)) >= c["n"]
    if k == "paragraphs":
        return len([p for p in re.split(r"\n\s*\n", t.strip()) if p.strip()]) == c["n"]
    if k == "bullets":
        return len([l for l in t.splitlines() if re.match(r"\s*[-*] \S", l)]) == c["n"]
    if k == "forbid":
        return not whole(t, c["word"])
    if k == "require":
        return len(re.findall(r"(?<![^\W_])" + re.escape(c["word"]) + r"(?![^\W_])", t, re.I | re.U)) >= c.get("times", 1)
    if k == "lowercase":
        return t == t.lower()
    if k == "uppercase":
        return t == t.upper()
    if k == "no_commas":
        return "," not in t
    if k == "ends_with":
        return t.rstrip().endswith(c["text"])
    if k == "starts_with":
        return t.lstrip().startswith(c["text"])
    if k == "quoted":
        s = t.strip()
        return len(s) > 1 and s[0] == '"' and s[-1] == '"'
    if k == "title":
        return re.search(r"<<[^<>\n]+>>", t) is not None
    if k == "json_keys":
        try:
            data = json.loads(t)
        except ValueError:
            return False
        return isinstance(data, dict) and set(c["keys"]) <= set(data)
    raise ValueError("unknown constraint " + k)


def main(argv):
    spec = json.loads(Path(argv[1]).read_text(encoding="utf-8"))
    try:
        text = Path("answer.txt").read_text(encoding="utf-8")
    except OSError as e:
        print(f"answer.txt: {e}")
        return 1
    bad = [c for c in spec if not holds(c, text)]
    print("\n".join("not respected: " + json.dumps(c, ensure_ascii=False) for c in bad) or "all respected")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
