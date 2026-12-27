"""Long answers in segments: protected content, splitting, the checks, the plan, the run (scripted client, no model)."""
import json
import re
import threading

import pytest

from tadamoo import longform as lf


# -- a client that plays a model --------------------------------------------------------------------------------------

class Model:
    """Answers by what the last user message asks; `script(call_no, messages)` may override with (text, finish)."""

    def __init__(self, script=None):
        self.calls = []
        self.script = script

    def chat_completion(self, messages, max_tokens=None, extra=None, timeout=0, on_delta=None, **_):
        self.calls.append({"messages": [dict(m) for m in messages], "max_tokens": max_tokens, "extra": extra})
        text, finish = self.script(len(self.calls), messages) if self.script else (self.reply(messages), "stop")
        if on_delta:
            on_delta("content", text)
        return {"choices": [{"message": {"role": "assistant", "content": text}, "finish_reason": finish}],
                "usage": {"prompt_tokens": 100, "completion_tokens": 50, "prompt_tokens_details": {"cached_tokens": 40}}}

    @staticmethod
    def reply(messages):
        last = messages[-1]["content"]
        part = re.search(r"Part (\d+) of (\d+)", last)
        src = re.search(r"-----\n(.*?)\n-----", last, re.S)
        if src and "Source of this part" in last:
            return src.group(1).replace("the", "il")        # a "translation" that keeps every marker
        if not part:
            return "{}"
        words = int(re.search(r"about (\d+) words", last).group(1))
        return f"Part {part.group(1)} body. " + " ".join(f"w{part.group(1)}x{i}" for i in range(words))


def run(model, spec, **kw):
    la = lf.LongAnswer(model, spec, clock=iter(range(10 ** 6)).__next__, **kw)
    events = [e for e in la.run() if e is not None]
    return la, events, [e for e in events if e["event"] == "done"][0]


SOURCE = """# Title

Intro with an image ![chart](img/chart.png) and a [link](https://example.com/a?b=1) and `code`.
See https://example.org/page. Cited [S1, S2] and a note[^1].

```mermaid
graph TD
  A[Start] --> B[End]
```

| a | b |
|---|---|
| 1 | 2 |

$$
x = y^2
$$

<div class="box">raw html</div>

[ref]: https://example.net/ "t"

[^1]: The footnote text.
"""


# -- protected content ------------------------------------------------------------------------------------------------

def test_protect_and_restore_are_exact():
    masked, prot = lf.protect(SOURCE)
    for original in ("img/chart.png", "https://example.com/a?b=1", "graph TD", "x = y^2", "raw html", "https://example.org/page"):
        assert original not in masked
    assert "[link](⟦URL" in masked and "|---|---|" in masked and "[S1, S2]" not in masked
    assert prot.restore(masked) == SOURCE.replace("\r\n", "\n")
    kinds = {re.sub(r"\d+$", "", k) for k in prot.items}
    assert {"IMG", "URL", "CODE", "IC", "MATH", "HTML", "REF", "CITE", "FN"} <= kinds


def test_front_matter_and_unclosed_fence_and_tilde_fence():
    masked, prot = lf.protect("---\ntitle: x\n---\nBody\n\n~~~py\nprint(1)\n~~~\n\n```\nnever closed\nmore")
    assert masked.startswith("⟦FM1⟧") and "print" not in masked and "never closed" not in masked
    assert prot.restore(masked) == "---\ntitle: x\n---\nBody\n\n~~~py\nprint(1)\n~~~\n\n```\nnever closed\nmore"


def test_a_link_around_code_restores_in_one_go():
    masked, prot = lf.protect("[the `x` page](http://a.b/`y`)")
    assert prot.restore(masked) == "[the `x` page](http://a.b/`y`)"


def test_marks_with_stray_spaces_are_normalised_and_unknown_ones_dropped():
    masked, prot = lf.protect("see ![a](b.png) now")
    key = lf.marks_in(masked)[0]
    assert lf.normalize_marks(f"x ⟦ {key} ⟧ y") == f"x ⟦{key}⟧ y"
    assert prot.restore("a ⟦ZZ9⟧ b") == "a  b"


# -- splitting --------------------------------------------------------------------------------------------------------

def test_units_keep_tables_lists_and_headings_whole():
    text = "# H\n\npara one\nline two\n\n| a | b |\n|---|---|\n| 1 | 2 |\n\n- item\n\n  continued\n- item 2\n\nlast"
    units = lf.split_units(text)
    assert units == ["# H", "para one\nline two", "| a | b |\n|---|---|\n| 1 | 2 |", "- item\n\n  continued\n- item 2", "last"]


def test_pack_glues_headings_and_never_cuts_a_table():
    table = "\n".join(["| a | b |", "|---|---|"] + [f"| {i} | {i} |" for i in range(300)])
    para = " ".join(f"word{i}." for i in range(900))
    pieces = lf.pack(lf.split_units(f"# One\n\n{para}\n\n{table}\n\n## Two\n\nshort"), 1200)
    assert any(table in p for p in pieces)
    assert all(not p.rstrip().endswith("## Two") for p in pieces)
    assert sum(lf.count_words(p) for p in pieces) == lf.count_words(f"# One\n\n{para}\n\n{table}\n\n## Two\n\nshort")
    assert pieces[0].startswith("# One")


def test_a_table_over_the_limit_is_cut_at_rows_with_its_header_repeated():
    rows = [f"| {i} | {i} |" for i in range(300)]
    table = "\n".join(["| a | b |", "|---|---|"] + rows)
    pieces = lf.pack(lf.split_units(f"intro\n\n{table}\n\nend"), 400)
    tables = [p for p in pieces if "| a | b |" in p]
    assert len(tables) > 1
    seen = []
    for p in tables:
        assert -1 not in lf.table_shapes(p) and set(lf.table_shapes(p)) == {2}
        seen += [ln for ln in p.split("\n") if ln in rows]
    assert seen == rows                                                     # no row lost, none twice, in order


def test_a_code_block_left_in_the_source_is_one_unit_and_a_huge_one_is_cut_at_lines():
    code = "```python\n" + "\n\n".join(f"x{i} = {i}" for i in range(40)) + "\n```"
    assert lf.split_units(f"before\n\n{code}\n\nafter") == ["before", code, "after"]
    big = "```python\n" + "\n".join(f"value_{i} = compute({i}, {i + 1}, {i + 2})" for i in range(400)) + "\n```"
    pieces = lf.pack(lf.split_units(big), 300)
    assert len(pieces) > 1 and all(p.startswith("```python\n") and p.rstrip().endswith("```") for p in pieces)
    assert sum(p.count("compute(") for p in pieces) == 400


# -- the checks -------------------------------------------------------------------------------------------------------

def codes(issues):
    return [i.code for i in issues]


def test_checks_find_each_problem():
    ok = ("Una frase normale della traduzione che non finisce in modo strano. Il gatto è nella casa e il cane non è con l'uomo che era là. "
          "Ogni parola di questo testo è diversa dalle altre e per questo non può essere una ripetizione, come si vede.")
    assert lf.check_segment(ok, expected_marks=[], language="it") == []
    assert "truncated" in codes(lf.check_segment("testo", finish="length"))
    assert "markers_missing" in codes(lf.check_segment("a ⟦IMG1⟧ b.", expected_marks=["IMG1", "URL2"]))
    assert "markers_extra" in codes(lf.check_segment("a ⟦IMG1⟧ ⟦IMG1⟧ b.", expected_marks=["IMG1"]))
    assert "markers_order" in codes(lf.check_segment("⟦CODE2⟧\n\n⟦CODE1⟧", expected_marks=["CODE1", "CODE2"]))
    assert "markers_order" not in codes(lf.check_segment("b ⟦URL2⟧ and ⟦URL1⟧.", expected_marks=["URL1", "URL2"]))
    assert "too_short" in codes(lf.check_segment("short text.", lo=50))
    assert "language" in codes(lf.check_segment("The quick brown fox jumps over the lazy dog and the cat is in the house of the man. " * 3, language="it"))
    assert "repeated" in codes(lf.check_segment("the same six words repeat here again. " * 30))
    assert "fence" in codes(lf.check_segment("```\ncode never closed"))
    assert "table" in codes(lf.check_segment("| a | b |\n|---|---|\n| 1 |", source=""))
    assert "table" in codes(lf.check_segment("| a | b | c |\n|---|---|---|", source="| a | b |\n|---|---|"))
    assert "cut_midword" in codes(lf.check_segment("This is a complete looking paragraph that stops in the mid"))
    assert "cut_midword" not in codes(lf.check_segment("# A heading without a stop"))
    assert "leaked" in codes(lf.check_segment("Certainly! Here is the text. " + "word " * 40))
    assert "empty" in codes(lf.check_segment("   "))


def test_translation_checks_numbers_headings_glossary_are_soft():
    src = "# Title\n\nWe sold 1,200 units of the engine."
    issues = lf.check_segment("Titolo\n\nAbbiamo venduto unità del motore.", source=src, mode="translate", glossary={"engine": "propulsore"})
    assert {"headings", "numbers", "glossary"} <= set(codes(issues))
    assert all(not i.hard for i in issues if i.code in ("headings", "numbers", "glossary"))


def test_seam_overlap_is_trimmed():
    prev = "one two three four five six seven eight nine ten eleven twelve"
    new = "five six seven eight nine ten eleven twelve and then more words"
    assert lf.trim_overlap(prev, new) == "and then more words"
    assert lf.trim_overlap(prev, "five six seven and fresh") == "five six seven and fresh"


def test_language_detection_and_names():
    en = "The cat is in the house and the dog is not with the man that was there for the day. " * 2
    it = "Il gatto è nella casa e il cane non è con l'uomo che era lì per tutto il giorno di oggi. " * 2
    assert lf.detect_language(en) == "en" and lf.detect_language(it) == "it" and lf.detect_language("short") == ""
    assert lf.language_code("Italiano") == "it" and lf.language_code("english") == "en" and lf.language_code("klingon") == ""


# -- the request ------------------------------------------------------------------------------------------------------

def test_spec_defaults_and_errors():
    spec = lf.Spec.from_request(True, "Write about rivers")
    assert (spec.mode, spec.task, spec.target_words, spec.retries, spec.protect) == ("write", "Write about rivers", lf.capacity().words, 1, True)         # no length: what one reply holds
    spec = lf.Spec.from_request({"mode": "translate", "target_language": "Italian"}, "Hello world")
    assert (spec.mode, spec.language, spec.source) == ("translate", "it", "Hello world")
    for bad, why in [({"mode": "poem"}, "mode"), ({"mode": "translate"}, "target_language"), ({"target_words": 5}, "target_words"),
                     ({"nope": 1}, "unknown field"), ({"retries": 9}, "retries"), ({"glossary": {"a": 1}}, "glossary"),
                     ({"mode": "rewrite"}, "instruction"), ({"outline": "x"}, "outline"), ({"mode": "translate", "target_language": "it", "outline": [{"heading": "a"}]}, "only for write")]:
        with pytest.raises(lf.LongformError, match=why):
            lf.Spec.from_request(bad, "text")
    with pytest.raises(lf.LongformError):
        lf.Spec.from_request({}, "")
    with pytest.raises(lf.LongformError):
        lf.Spec.from_request("yes", "x")


def test_the_size_a_person_chose_decides_whether_anything_is_declared():
    fixed = lf.Spec.from_request({"target_words": 5000}, "x")
    assert fixed.target_words == 5000 and fixed.declared is True                    # unchanged: the old shape, still a fixed target
    heuristic = lf.Spec.from_request({"size": "heuristic"}, "Write about rivers")
    assert heuristic.target_words == 0 and heuristic.declared is False              # no number fills in behind its back: the estimate is free
    hybrid = lf.Spec.from_request({"size": "hybrid", "target_words": 9000}, "x")
    assert hybrid.target_words == 9000 and hybrid.declared is False                 # a number, but not declared: it bounds the estimate, does not replace it
    with pytest.raises(lf.LongformError, match="size"):
        lf.Spec.from_request({"size": "bogus"}, "x")


# -- when a request needs parts ---------------------------------------------------------------------------------------

@pytest.mark.parametrize("text,expected", [
    ("Write a report of 10,000 words on rivers", ("write", 10000)),
    ("Scrivi un racconto di 10.000 parole", ("write", 10000)),
    ("write an essay of 20 pages", ("write", 9000)),
    ("write 8k words about it", ("write", 8000)),
    ("Scrivimi il capitolo 3 del libro", None),
    ("write a 500 word summary", None),
    ("Write a poem", None),
    ("what is a chapter in a book", None),
    ("Traduci in inglese: " + "parola " * 7000, ("translate", 7003)),
    ("Translate this: short text", None),
    ("riscrivi questo " + "testo " * 7000, ("rewrite", 7002)),
    ("Analizza questo documento: " + "testo " * 14000, ("write", 7001)),
    ("Scrivi un testo di 6500 parole sui fiumi d'Europa", None),                             # 80 % of it fits a reply of the general capacity: one go
    ("Write a text of 5900 words about the rivers of Europe", None),                           # a reply of the general capacity holds 6000 words
    ("Write a text of 7500 words about the rivers of Europe", None),                           # 80 % of 7500 is the 6000 a reply holds: still one go
    ("Write a text of 7600 words about the rivers of Europe", ("write", 7600)),                # not even the low end fits: the parts start at once
    ("Scrivi un testo di 6000 parole sui fiumi d'Europa", None),
    ("Write a chapter about the rivers of Europe", None),
    ("Translate this into Italian: " + "the " * 5900, None),
    ("Translate this into Italian: " + "the " * 7500, ("translate", 7504)),
], ids=lambda v: str(v)[:40])
def test_detect_long_request(text, expected):
    found = lf.detect_long_request(text)
    assert (found and (found["mode"], found["words"])) == expected
    if found:
        assert found["parts"] == lf.chunk_count(found["words"])


def test_words_and_tokens_are_converted_in_one_place_by_language():
    assert lf.GENERAL_REPLY_TOKENS == 10000 and lf.WORDS_PER_TOKEN_PERCENT == 60
    assert lf.capacity().words == 6000 and lf.capacity(15000).words == 9000 and lf.capacity(15000, 50).words == 7500
    assert lf.capacity(0, 0) == lf.Capacity() and lf.capacity(-5, -5) == lf.Capacity()          # nothing set, nothing measured: the general numbers
    cap = lf.capacity(15000)
    assert cap.tokens_for(9000) == 15000 and cap.tokens_for(600) == 1000                         # the one place words and tokens are converted
    assert lf.request_language("Write a text of words about the rivers of Europe") == "en"
    assert lf.request_language("Scrivi un testo di mille parole sui fiumi che attraversano l'Europa") == "it"
    assert lf.detect_long_request("Write a text of 11500 words about the rivers of Europe", cap=cap)["tokens"] == 19167
    assert lf.parse_hint("Write about rivers\n\n[long answer: mode=write]")["words"] == lf.capacity().words        # a hint with no words: what a reply holds


# -- the plan ---------------------------------------------------------------------------------------------------------

def test_chunk_count_keeps_parts_within_what_a_reply_holds():
    cap = lf.capacity(15000)
    assert cap.words == 9000 and not hasattr(lf, "part_floor") and not hasattr(lf, "continuations")      # nothing is a quarter of anything
    assert lf.chunk_count(30000, 0, cap.words) == 4                                              # a story of 30,000 words
    assert lf.chunk_count(10000, 0, 2000) == 5 and lf.chunk_count(10000, 1500, 2500) == 7 and lf.chunk_count(300, 0, 2000) == 1
    assert lf.chunk_count(10000, 100, 2500) == 100               # a part size the person gives is followed
    assert lf.chunk_count(40000, 3000, 2500) == 16               # nor above what a part holds
    for words in (2000, 5000, 12345, 90000):
        for size in (700, 1000, 2000, 2500, 3000):
            assert words / lf.chunk_count(words, size, 2500) <= 2500


def test_a_plan_made_by_the_model_follows_the_same_part_size():
    segs = lf.chunks_from_outline(outline(*[1000] * 10), 10000, 0, 2000)
    assert len(segs) == 5 and all(s.words == 2000 for s in segs)
    cap = lf.capacity(15000)
    assert lf.Spec.from_request({"mode": "write", "task": "t", "target_words": 20000}, "", cap).segment() == 9000       # a part holds what a reply holds
    with pytest.raises(lf.LongformError, match="segment_words"):
        lf.Spec.from_request({"mode": "write", "task": "t", "segment_words": 9100}, "", cap)


def outline(*sizes):
    return [{"heading": f"S{i}", "goal": f"goal {i}", "target_words": w, "key_points": [f"p{i}a", f"p{i}b"]} for i, w in enumerate(sizes, 1)]


def test_chunks_follow_the_words_of_the_sections():
    segs = lf.chunks_from_outline(outline(3000, 500, 500, 6000), 10000, 1500)
    assert len(segs) == 7 and sum(s.words for s in segs) in range(9995, 10006)
    assert [r[0] for r in segs[0].rows] == [1] and segs[0].rows[0][2] is True
    assert [r[0] for r in segs[2].rows] == [1, 2, 3, 4] and segs[2].rows[0][2] is False and segs[2].rows[1][2] is True
    seen = {r[0] for s in segs for r in s.rows}
    assert seen == {1, 2, 3, 4}
    assert sum(1 for s in segs for r in s.rows if r[2]) == 4                    # each section begins exactly once
    assert segs[1].goal.startswith("Continue: goal 1") and "p1a" in segs[1].points


def test_a_single_short_section_is_one_part():
    segs = lf.chunks_from_outline(outline(900), 900)
    assert len(segs) == 1 and segs[0].rows == [(1, "S1", True)]


def test_outline_parse_and_fallbacks():
    reply = 'Sure: {"title": "T", "sections": [{"heading": "A", "goal": "g", "target_words": 100, "key_points": ["x"]}, {"heading": "B", "goal": "h", "target_words": 300}]}'
    title, segs = lf.parse_outline(reply, 2, 4000)
    assert title == "T" and [s.words for s in segs] == [1000, 3000]
    assert lf.parse_outline("no json here", 2, 100) is None
    assert lf.parse_outline('{"sections": []}', 2, 100) is None


# -- the run: write ---------------------------------------------------------------------------------------------------

CAP = lf.capacity(1700, 60)             # a small reply, so the scripted parts of a run stay short
PART = CAP.words


def spec_for(**kw):
    base = {"mode": "write", "task": "Write about rivers", "target_words": 3 * PART, "segment_words": PART, "outline": outline(PART, PART, PART)}
    base.update(kw)
    return lf.Spec.from_request(base, "", CAP)


def test_planned_text_is_written_part_by_part_with_the_plan_in_every_call():
    model = Model()
    la, events, done = run(model, spec_for(segment_words=PART))
    assert [e["event"] for e in events if e["event"] != "delta"][:2] == ["plan", "segment_start"]
    assert done["finish"] == "stop" and done["segments"] == 3 and done["of"] == 3 and done["stopped"] == ""
    assert len(model.calls) == 3                                           # no planning call: the model's plan was given
    for k, call in enumerate(model.calls, 1):
        system = call["messages"][0]
        assert system["role"] == "system" and f"1. S1: goal 1 (about {PART} words)" in system["content"] and "3. S3" in system["content"]
        last = call["messages"][-1]["content"]
        assert f"Part {k} of 3." in last and f"goal {k}" in last and f"Length: about {PART} words" in last
        assert "reasoning_effort" not in call["extra"] and call["max_tokens"] is None      # the caller's own level, and no limit of ours on a part
    assert "Begin the text." in model.calls[0]["messages"][-1]["content"]
    assert "Do not conclude." in model.calls[1]["messages"][-1]["content"]
    assert "close the text properly" in model.calls[2]["messages"][-1]["content"]
    # a new text carries a line for each part done and the end of the text, never the earlier parts: the prompt stays the size of one part
    assert [m["role"] for m in model.calls[2]["messages"]] == ["system", "user"]
    assert "Already written, one line per part" in model.calls[2]["messages"][-1]["content"] and "The text so far ends with" in model.calls[2]["messages"][-1]["content"]
    text = "".join(e["text"] for e in events if e["event"] == "delta")
    assert text == la.text() and text.count("Part 1 body.") == 1 and "Part 3 body." in text
    assert done["usage"]["calls"] == 3 and done["usage"]["cached_tokens"] == 120


def test_rolling_layout_carries_one_line_per_part_and_the_end_of_the_text():
    model = Model()
    la, events, done = run(model, spec_for(segment_words=PART, context_tokens=2000))
    last = model.calls[2]["messages"]
    assert [m["role"] for m in last] == ["system", "user"]
    body = last[-1]["content"]
    assert "Already written, one line per part:\n1. S1 (done)\n2. S2 (done)" in body
    assert "The text so far ends with" in body and "w2x" in body
    assert any(e["event"] == "segment_start" and e["layout"] == "rolling" for e in events)


def test_the_model_plans_when_no_outline_is_given():
    outline_reply = json.dumps({"title": "Rivers", "sections": [{"heading": h, "goal": "g", "target_words": PART, "key_points": []} for h in "ABC"]})

    def script(n, messages):
        return (outline_reply, "stop") if n == 1 else (Model.reply(messages), "stop")
    model = Model(script)
    spec = lf.Spec.from_request({"mode": "write", "task": "rivers", "target_words": 3 * PART, "segment_words": PART}, "", CAP)
    la, events, done = run(model, spec)
    assert done["segments"] == 3 and len(model.calls) == 4
    assert "Title: Rivers" in model.calls[1]["messages"][0]["content"]
    plan = [e for e in events if e["event"] == "plan"][0]
    assert not plan["fallback"] and [s["heading"] for s in plan["segments"]] == ["A", "B", "C"]


def test_a_plan_that_cannot_be_read_falls_back_to_even_parts_and_says_so():
    def script(n, messages):
        return ("I cannot do JSON", "stop") if n <= 2 else (Model.reply(messages), "stop")
    la, events, done = run(Model(script), lf.Spec.from_request({"mode": "write", "task": "t", "target_words": 2 * PART, "segment_words": PART}, "", CAP))
    assert [e for e in events if e["event"] == "plan"][0]["fallback"] is True and done["segments"] == 2


def test_a_cut_part_is_continued_and_a_part_that_stays_cut_is_reported():
    def script(n, messages):
        if n == 1:
            return ("First half of the text ", "length")
        if n == 2:
            assert messages[-2] == {"role": "assistant", "content": "First half of the text "} and "Continue exactly" in messages[-1]["content"]
            return ("and the second half of the text, whole and finished properly.", "stop")
        return ("Cut again ", "length")
    la, events, done = run(Model(script), spec_for(outline=outline(PART, PART), target_words=2 * PART, retries=0))
    assert la.parts[0] == "First half of the text and the second half of the text, whole and finished properly."
    assert done["finish"] == "length"                                      # never delivered as complete
    assert [w["code"] for w in done["warnings"]].count("truncated") == 1 and "truncated" in {w["code"] for w in done["warnings"]}


def test_a_part_cut_inside_a_word_goes_on_from_the_word_before_it():
    sent = []

    def script(n, messages):
        if n == 1:
            return ("The international rel", "length")
        sent.append(messages[-2]["content"])
        return ("relations of states are old, and the rules that hold them together are older still, as every student of the subject learns.", "stop")
    la, events, done = run(Model(script), spec_for(outline=outline(PART), target_words=PART, retries=0))
    assert sent == ["The international "]
    assert la.parts[0].startswith("The international relations of states are old") and "relrelations" not in la.parts[0]


def test_a_short_part_is_kept_and_not_asked_again():
    model = Model(lambda n, m: ("tiny.", "stop"))
    la, events, done = run(model, spec_for(outline=outline(PART), target_words=PART))
    assert len(model.calls) == 1 and [w["code"] for w in done["warnings"]] == ["too_short"] and done["segments"] == 1
    assert [e for e in events if e["event"] == "segment_done"][0]["retries"] == 0


def test_the_closing_event_of_a_part_says_how_it_ended_what_it_cost_and_what_it_was_asked():
    la, events, done = run(Model(lambda n, m: ("tiny.", "stop")), spec_for(outline=outline(PART), target_words=PART))
    part = [e for e in events if e["event"] == "segment_done"][0]
    assert part["finish"] == "stop" and part["calls"] == 1 and part["prompt_tokens"] == 100 and part["completion_tokens"] == 50
    assert part["request"].startswith("Part 1 of 1.") and len(part["request"]) <= lf.REQUEST_KEPT


def asked_words_of(messages):
    return int(re.search(r"Length: about (\d+) words", messages[-1]["content"]).group(1))


def test_one_short_part_changes_no_plan_and_three_short_ones_cut_the_parts_left_to_what_they_wrote():
    got = int(0.65 * PART)                                                         # between half of what was asked and the band
    once = Model(lambda n, m: (" ".join(f"w{n}x{i}" for i in range(got if n == 1 else asked_words_of(m))) + ".", "stop"))
    la, events, done = run(once, spec_for(outline=outline(*[PART] * 5), target_words=5 * PART))
    assert not [e for e in events if e["event"] == "replan"] and done["segments"] == 5                   # one short part is noise
    short = Model(lambda n, m: (" ".join(f"w{n}x{i}" for i in range(got if n <= 3 else asked_words_of(m))) + ".", "stop"))
    la, events, done = run(short, spec_for(outline=outline(*[PART] * 5), target_words=5 * PART))
    replan = [e for e in events if e["event"] == "replan"]
    assert replan[0]["after"] == 3 and replan[0]["size"] == got
    left = replan[0]["segments"]
    assert all(s["words"] <= got for s in left) and abs(sum(s["words"] for s in left) - (2 * PART + 3 * (PART - got))) <= len(left)    # the words missing go on
    assert [s["index"] for s in left] == list(range(4, 4 + len(left)))
    assert done["stopped"] == "" and done["segments"] == len(short.calls)


def test_after_a_cut_parts_that_fill_what_they_are_asked_grow_back_and_never_past_what_a_part_holds():
    got = int(0.65 * PART)
    model = Model(lambda n, m: (" ".join(f"w{n}x{i}" for i in range(got if n <= 3 else asked_words_of(m))) + ".", "stop"))
    la, events, done = run(model, spec_for(outline=outline(*[PART] * 8), target_words=8 * PART))
    sizes = [e["size"] for e in events if e["event"] == "replan"]
    assert sizes[0] == got and len(sizes) >= 2 and sizes[1] > got and max(sizes) <= PART


def test_a_part_inside_the_band_or_under_half_of_what_was_asked_changes_no_plan():
    inside = Model(lambda n, m: (" ".join(f"w{n}x{i}" for i in range(int(0.85 * asked_words_of(m)))) + ".", "stop"))
    la, events, done = run(inside, spec_for(outline=outline(PART, PART, PART)))
    assert not [e for e in events if e["event"] == "replan"] and done["segments"] == 3
    failing = Model(lambda n, m: (" ".join(f"w{n}x{i}" for i in range(int(0.3 * asked_words_of(m)))) + ".", "stop"))
    la, events, done = run(failing, spec_for(retries=0, outline=outline(PART, PART, PART)))
    assert not [e for e in events if e["event"] == "replan"] and done["stopped"] == "short_segments"


def test_a_text_that_keeps_coming_short_stops_visibly():
    model = Model(lambda n, m: ("Short part that is far too small to count.", "stop"))
    la, events, done = run(model, spec_for(retries=0, outline=outline(*[PART] * 5), target_words=5 * PART))
    assert done["stopped"] == "short_segments" and done["finish"] == "length" and done["segments"] == 2 and done["of"] == 5
    assert "stopped_short" in {w["code"] for w in done["warnings"]}


def test_a_repeated_part_is_not_kept_silently():
    body = "This paragraph is long enough to count as a real paragraph of the first part of the text, and it says something. "
    def script(n, messages):
        return (body * 3 + "w " * 800, "stop")
    la, events, done = run(Model(script), spec_for(retries=0, outline=outline(PART, PART), target_words=2 * PART))
    assert "duplicate" in {w["code"] for w in done["warnings"]}


def test_cancel_between_parts_returns_what_was_written():
    cancel = threading.Event()
    model = Model()
    orig = model.chat_completion

    def once(*a, **k):
        r = orig(*a, **k)
        cancel.set()
        return r
    model.chat_completion = once
    la, events, done = run(model, spec_for(), cancel=cancel)
    assert done["stopped"] == "cancelled" and done["segments"] <= 1 and done["finish"] == "length"
    assert len(model.calls) == 1


def test_a_model_error_is_raised_after_the_delivered_parts():
    def script(n, messages):
        if n == 2:
            raise RuntimeError("engine died")
        return (Model.reply(messages), "stop")
    seen = []
    la = lf.LongAnswer(Model(script), spec_for(retries=0))
    with pytest.raises(RuntimeError, match="engine died"):
        for ev in la.run():
            seen.append(ev)
    assert any(e and e["event"] == "delta" for e in seen)


def test_system_and_earlier_turns_ride_ahead_of_the_parts():
    model = Model()
    prior = [{"role": "user", "content": "context question"}, {"role": "assistant", "content": "context answer"}]
    run(model, spec_for(outline=outline(PART), target_words=PART), prior=prior, system="Be terse.")
    msgs = model.calls[0]["messages"]
    assert msgs[0]["content"].startswith("Be terse.") and msgs[1:3] == prior


# -- the run: translate and rewrite -----------------------------------------------------------------------------------

def test_translation_carries_protected_content_through_unchanged():
    src = SOURCE + "\n\n" + "\n\n".join(f"Paragraph {i} of the text is here, with the words and the rest of it." for i in range(150))
    model = Model()
    spec = lf.Spec.from_request({"mode": "translate", "target_language": "it", "segment_words": 400}, src)
    la, events, done = run(model, spec)
    out = la.text()
    assert done["segments"] > 2 and done["finish"] == "stop"
    for original in ("![chart](img/chart.png)", "https://example.com/a?b=1", "```mermaid\ngraph TD\n  A[Start] --> B[End]\n```",
                     "$$\nx = y^2\n$$", '<div class="box">raw html</div>', "[S1, S2]", "note[^1].", "`code`"):
        assert out.count(original) == 1, original
    assert "⟦" not in out and "il" in out
    assert not [w for w in done["warnings"] if w["code"] in ("markers_missing", "markers_lost")]
    first = model.calls[0]["messages"][-1]["content"]
    assert "⟦" in first and "img/chart.png" not in first and "example.com" not in first


def test_a_dropped_marker_is_asked_again_and_a_persistent_one_is_reported_and_put_back():
    src = "Before the image.\n\n![pic](p.png)\n\nAfter the image, with enough words to be a part of the text."
    calls = []

    def once(n, messages):
        calls.append(n)
        text = Model.reply(messages)
        return (re.sub(r"⟦IMG\d+⟧", "", text), "stop") if n == 1 else (text, "stop")
    spec = lf.Spec.from_request({"mode": "translate", "target_language": "it"}, src)
    la, events, done = run(Model(once), spec)
    assert len(calls) == 2 and la.text().count("![pic](p.png)") == 1 and done["warnings"] == []

    always = Model(lambda n, m: (re.sub(r"⟦IMG\d+⟧", "", Model.reply(m)), "stop"))
    la, events, done = run(always, spec)
    assert la.text().count("![pic](p.png)") == 1                           # put back at the end of its part, never lost
    assert "markers_lost" in {w["code"] for w in done["warnings"]}
    assert [e for e in events if e["event"] == "segment_done"][0]["retries"] == 1


def test_protection_can_be_turned_off():
    spec = lf.Spec.from_request({"mode": "rewrite", "instruction": "shorter", "protect": False}, "A [link](http://x.y) here with words enough.")
    model = Model()
    run(model, spec)
    assert "http://x.y" in model.calls[0]["messages"][-1]["content"]


def test_a_source_that_needs_too_many_parts_is_refused_up_front():
    spec = lf.Spec.from_request({"mode": "translate", "target_language": "it", "segment_words": 200, "max_segments": 2}, "word " * 2000)
    with pytest.raises(lf.LongformError, match="over the limit"):
        list(lf.LongAnswer(Model(), spec).run())


def test_the_control_line_is_read_and_removed():
    got = lf.parse_hint("Write about rivers\n\n[long answer: mode=write; words=4000; language=Italian]", lf.capacity(5000))
    assert got["text"] == "Write about rivers" and (got["mode"], got["words"], got["parts"]) == ("write", 4000, 2) and got["fields"]["language"] == "Italian"
    assert lf.parse_hint("Translate\n\n[long answer: mode=bogus]")["mode"] == "write"
    assert lf.parse_hint("a message about [long answer: x] in the middle\nand more") is None
    assert lf.parse_hint("no line") is None


def test_the_size_is_fixed_for_a_line_that_names_none_a_line_from_before_it_existed():
    assert lf.parse_hint("x\n\n[long answer: mode=write; words=4000]")["size"] == "fixed"             # unchanged: no size field, no behavior change
    assert lf.parse_hint("x\n\n[long answer: mode=write; size=heuristic]")["size"] == "heuristic"
    assert lf.parse_hint("x\n\n[long answer: mode=write; size=hybrid; words=9000]")["size"] == "hybrid"
    assert lf.parse_hint("x\n\n[long answer: mode=write; size=bogus; words=10]")["size"] == "fixed"    # an unknown size is never silently honored


def test_cancel_while_planning_ends_cleanly():
    cancel = threading.Event()
    cancel.set()
    la = lf.LongAnswer(Model(lambda n, m: ("{}", "stop")), lf.Spec.from_request({"mode": "write", "task": "t", "target_words": 3000}, ""), cancel=cancel)
    events = [e for e in la.run() if e]
    assert events[-1]["event"] == "done" and events[-1]["stopped"] == "cancelled" and events[-1]["segments"] == 0


def test_a_request_is_split_into_its_instruction_and_its_source():
    assert lf.split_request("Translate into Italian\n\nThe river runs.\n\nIt is long.") == ("Translate into Italian", "The river runs.\n\nIt is long.")
    assert lf.split_request("Just one paragraph of text to translate.") == ("", "Just one paragraph of text to translate.")
    long_head = " ".join(["word"] * 80)
    assert lf.split_request(long_head + "\n\nsecond") == ("", long_head + "\n\nsecond")          # a long first paragraph is the text itself


@pytest.mark.parametrize("text,code", [("Traduci in inglese questo testo", "en"), ("Translate this English text into Italian:", "it"),
                                       ("Please translate into German", "de"), ("Translate this", ""), ("Rewrite it in a friendlier tone", "")])
def test_the_language_a_request_translates_into(text, code):
    assert lf.target_language(text) == code


def test_a_segment_asks_the_writer_for_the_planned_task_and_adds_where_the_text_ended():
    spec = lf.Spec(mode="write", task="t", target_words=4000)
    seg = lf.Segment(1, heading="H", goal="the goal", points=["a"], words=2000, rows=[(2, "H", True)], instruction="Write the second chapter.")
    asked = lf.segment_request(spec, seg, 2, 2000, True, anchor="the end of it")
    assert "Your task for this part:\nWrite the second chapter." in asked and "Goal:" not in asked and "- a" in asked and "the end of it" in asked
    seg.instruction = ""
    assert "Goal: the goal" in lf.segment_request(spec, seg, 2, 2000, True)


def test_the_short_calls_take_the_side_fields_and_a_form_and_the_writer_neither(monkeypatch):
    monkeypatch.setattr(lf, "_side", lambda client=None: {"session": "tech"})
    seen = []

    class Spy:
        def chat_completion(self, messages, max_tokens=None, extra=None, timeout=0, on_delta=None, **kw):
            seen.append((extra, kw))
            return {"choices": [{"message": {"role": "assistant", "content": "{}"}, "finish_reason": "stop"}], "usage": {}}
    la = lf.LongAnswer(Spy(), lf.Spec(mode="write", task="t", target_words=100), clock=iter(range(10 ** 6)).__next__)
    list(la._call([{"role": "user", "content": "x"}], 50, side=True, response_format={"type": "json_schema"}))
    list(la._call([{"role": "user", "content": "x"}], 50))
    assert seen[0][0]["session"] == "tech" and seen[0][1] == {"temperature": 0.0, "response_format": {"type": "json_schema"}}
    assert "session" not in seen[1][0] and seen[1][1] == {}


class TestSeparateTexts:
    def test_a_count_of_chapters_with_a_writing_verb_gives_one_title_each(self):
        got = lf.separate_texts("Write a book on Vibe Coding: 10 chapters, one by one")
        assert (got["kind"], got["count"]) == ("chapter", 10)
        assert got["titles"][0] == "Chapter 1" and len(got["titles"]) == 10

    def test_the_count_may_be_a_word_and_the_titles_follow_the_language(self):
        got = lf.separate_texts("scrivi i dodici capitoli di una guida")
        assert got["count"] == 12 and got["titles"][1] == "Capitolo 2"

    def test_a_numbered_list_as_long_as_the_count_names_the_pieces(self):
        got = lf.separate_texts("write the 3 chapters:\n1. Intro\n2. Tools\n3. Wrap up")
        assert got["titles"] == ["Intro", "Tools", "Wrap up"]

    def test_no_writing_verb_one_piece_or_too_many_is_not_a_set_of_texts(self):
        assert lf.separate_texts("summarize the 10 chapters of this book") is None
        assert lf.separate_texts("write 1 chapter") is None
        assert lf.separate_texts("write 99 chapters") is None
        assert lf.separate_texts("write a long report") is None


# -- a stated length is an order of magnitude -------------------------------------------------------------------------

def test_a_stated_length_is_approximate_unless_the_request_says_exact():
    assert lf.length_band(30000) == (24000, 37500) and lf.length_band(30000, True) == (29100, 30900)
    for exact in ("Scrivi esattamente 30000 parole", "write exactly 500 words", "Scrivi di preciso 700 parole"):
        assert lf.asks_exactly(exact)
    assert not lf.asks_exactly("Scrivi un racconto di 30000 parole") and not lf.asks_exactly("")
    assert lf.Spec.from_request({"mode": "write", "task": "Write exactly 20000 words about rivers"}, "", CAP).exact is True
    assert lf.Spec.from_request({"mode": "write", "task": "Write 20000 words about rivers"}, "", CAP).exact is False
    assert lf.Spec.from_request({"mode": "write", "task": "Write about rivers", "exact": True}, "", CAP).exact is True


def test_there_is_no_most_of_parts_and_the_person_may_give_one():
    assert not hasattr(lf, "TARGET_WORDS_RANGE") and not hasattr(lf, "max_segments")                      # a text may be as long as it is asked
    assert lf.Spec.from_request({"mode": "write", "task": "t", "target_words": 5_000_000}, "", CAP).target_words == 5_000_000
    spec = lf.Spec.from_request({"mode": "write", "task": "t", "target_words": 5 * PART}, "", CAP)
    assert spec.segments_cap() == float('inf')
    assert lf.Spec.from_request({"mode": "write", "task": "t", "max_segments": 4}, "", CAP).segments_cap() == 4


def test_a_model_that_writes_a_share_of_what_it_is_asked_is_cut_once_and_then_asked_for_more_never_in_a_spiral():
    model = Model(lambda n, m: (" ".join(f"w{n}x{i}" for i in range(int(0.7 * asked_words_of(m)))) + ".", "stop"))
    la, events, done = run(model, spec_for(outline=outline(*[PART] * 12), target_words=12 * PART))
    sizes = [e["size"] for e in events if e["event"] == "replan"]
    assert sizes and sizes[0] < PART and sizes == sorted(sizes) and sizes[-1] <= PART and done["stopped"] == ""       # one cut, then only growing back
    asked = [asked_words_of(c["messages"]) for c in model.calls]
    planned = [e["words"] for e in events if e["event"] == "segment_start"]
    assert asked[-1] > planned[-1] and done["words"] >= 0.8 * 12 * PART
