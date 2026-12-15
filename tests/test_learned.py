"""Learned capabilities, the part that records and measures: kinds of values, the trace of a request, the proof that a task worked, the
library in the user's data, the card that says whether a request is worth a recipe, and the runs of calls shared by different requests."""
import json
import threading
import time

import pytest

from tadamoo import untrusted
from tadamoo.learned import kinds, pieces, steps, witness, worth
from tadamoo.learned.capture import Capture, file_trace
from tadamoo.learned.report import report
from tadamoo.learned.store import DEFAULTS, Library
from tadamoo.learned.trace import TraceRecorder, teaches

NOW = 1_800_000_000.0


def step(n, name, arguments=None, result="", *, effect="irreversible", status="completed", decision="executed", **extra):
    out = {"n": n, "call_id": f"call_{n}", "name": name, "arguments": arguments or {}, "result": result, "status": status, "decision": decision,
           "effect": effect, "outward": False, "tool": "sig", "turn": n, "untrusted": False}
    try:
        out["json"] = json.loads(result)
    except ValueError:
        pass
    return {**out, **extra}


def trace(request, steps_, *, turns=3, result="done", ts=NOW, ident=None, **extra):
    return {"id": ident or f"trc_{abs(hash((request, ts))) % 10**10:010d}", "ts": ts, "request": request, "signature": kinds.signature(request), "result": result,
            "turns": turns, "tokens": 900, "reasoning_chars": 400, "written_chars": 80, "seconds": 12.0, "state": {}, "steps": steps_, "settled": False, **extra}


def phone(number, turns=3, ts=NOW, purpose="conferma"):
    """A phone call as the model made it: the call, then its end with the words that were said."""
    return trace(f"chiama il {number} per la {purpose}", [
        step(1, "phone_call", {"number": number, "purpose": purpose}, json.dumps({"call_id": f"c{number[-3:]}", "status": "calling"})),
        step(2, "phone_close", {"call_id": f"c{number[-3:]}"}, json.dumps({"status": "ended", "transcript": "pronto, confermo"}))], turns=turns, ts=ts)


@pytest.fixture
def library(tmp_path):
    lib = Library(tmp_path / "learned", clock=lambda: NOW)
    lib.set(enabled=True)
    return lib


# -- kinds of values -------------------------------------------------------------------------------------------


def test_the_values_of_a_request_are_found_with_their_kind():
    found = kinds.find('chiama il +39 333 1234567 e scrivi a mario@example.org "arrivo tardi" entro il 2026-12-20, 3 volte, vedi C:\\dati\\note.txt')
    assert [(k, v) for k, v, _, _ in found] == [("phone", "+39 333 1234567"), ("email", "mario@example.org"), ("text", "arrivo tardi"),
                                               ("date", "2026-12-20"), ("number", "3"), ("path", "C:\\dati\\note.txt")]


def test_a_short_number_is_a_number_and_a_long_one_a_phone():
    assert kinds.kind_of("3331234567") == "phone" and kinds.kind_of("42") == "number" and kinds.kind_of(42) == "number"
    assert kinds.kind_of("docs/piano.md") == "path" and kinds.kind_of("https://example.org/a") == "url" and kinds.kind_of("arrivo tardi") == "text"
    assert kinds.kind_of(True) == "bool" and kinds.kind_of(["a"]) == "list"


def test_two_requests_that_differ_only_in_their_values_are_the_same_kind():
    assert kinds.signature("chiama il 3331234567 per la conferma") == kinds.signature("chiama il 3479876543 per la conferma")
    assert kinds.signature("chiama il 3331234567 per la conferma") != kinds.signature("manda un messaggio al 3331234567 per la conferma")
    assert kinds.signature("ok") == ""


# -- proof that a task worked ----------------------------------------------------------------------------------


def test_a_file_tool_is_proven_by_a_new_file_that_is_not_empty():
    made = step(1, "write_file", {"path": "a.txt"}, "written", effect="reversible", file={"exists": True, "size": 12, "fresh": True})
    assert witness.proof(made) == {"kind": "file", "path": "a.txt", "size": 12}
    for nearly in ({"exists": True, "size": 0, "fresh": True}, {"exists": True, "size": 12, "fresh": False}, {"exists": False}, None):
        assert witness.proof({**made, "file": nearly}) is None


def test_a_phone_call_is_proven_by_its_end_with_the_words_said():
    end = step(2, "phone_close", {"call_id": "c1"}, json.dumps({"status": "ended", "transcript": "pronto"}))
    assert witness.proof(end) == {"kind": "id_state", "id": "c1", "state": "ended"}
    assert witness.proof(step(2, "phone_close", {"call_id": "c1"}, json.dumps({"status": "ended", "transcript": " "}))) is None
    assert witness.proof(step(2, "phone_close", {"call_id": "c1"}, json.dumps({"status": "failed", "transcript": "x"}))) is None
    assert witness.proof(step(2, "phone_close", {}, json.dumps({"status": "ended", "transcript": "x"}))) is None
    assert witness.proof(step(1, "phone_call", {"number": "1"}, json.dumps({"call_id": "c1", "status": "calling"}))) is None        # started is not held


def test_a_server_tool_is_proven_by_an_identifier_with_a_final_state_or_an_http_status():
    assert witness.proof(step(1, "crm_create", {}, json.dumps({"id": 7, "status": "created"}), mcp=True)) == {"kind": "id_state", "id": "7", "state": "created"}
    assert witness.proof(step(1, "crm_post", {}, json.dumps({"status_code": 201}), mcp=True)) == {"kind": "http", "status": 201}
    assert witness.proof(step(1, "crm_create", {}, json.dumps({"id": 7, "status": "pending"}), mcp=True)) is None
    assert witness.proof(step(1, "crm_create", {}, json.dumps({"status": "created"}), mcp=True)) is None
    assert witness.proof(step(1, "crm_post", {}, json.dumps({"status_code": 500}), mcp=True)) is None
    assert witness.proof(step(1, "crm_create", {}, json.dumps({"id": 7, "status": "created"}))) is None                               # not a server tool: no check for it


def test_a_tool_without_a_check_and_a_call_that_failed_prove_nothing():
    assert witness.proof(step(1, "shell_command", {"command": "del x"}, json.dumps({"exit_code": 0}))) is None
    assert witness.proof(step(1, "write_file", {"path": "a"}, "no", status="failed", file={"exists": True, "size": 3, "fresh": True})) is None
    assert witness.proof(None) is None


# -- the way and the tries -------------------------------------------------------------------------------------


def test_tries_are_told_from_the_way():
    t = trace("chiama Mario Rossi per la conferma", [
        step(1, "find_capability", {"query": "phone"}, "phone_call", effect="pure"),
        step(2, "contacts_find", {"name": "Mario Rossi"}, json.dumps({"number": "3331234567"}), effect="pure"),
        step(3, "read_file", {"path": "note.txt"}, "niente di utile", effect="pure"),
        step(4, "phone_call", {"number": "333123456"}, "Tool execution error: bad number", status="failed"),
        step(5, "phone_call", {"number": "3331234567", "purpose": "conferma"}, json.dumps({"call_id": "c9x1", "status": "calling"})),
        step(6, "phone_close", {"call_id": "c9x1"}, json.dumps({"status": "ended", "transcript": "ok"}))])
    assert steps.fingerprint(t) == ("contacts_find", "phone_call", "phone_close")          # the reading whose result was used stays; the unused one and the failure go
    assert steps.closing(t)["n"] == 6


def test_where_a_value_came_from():
    t = trace("chiama Mario Rossi per la conferma", [], ts=time.mktime((2026, 12, 15, 10, 0, 0, 0, 0, -1)))
    before = [step(1, "contacts_find", {}, json.dumps({"number": "3331234567"}), effect="pure")]
    assert steps.origin("Mario Rossi", t, before) == "words" and steps.origin("3331234567", t, before) == "copy"
    assert steps.origin("2026-12-15", t, before) == "date" and steps.origin("2026-12-14", t, before) == "" and steps.origin("gentile cliente", t, before) == ""


# -- the trace of a request ------------------------------------------------------------------------------------


def events(rec, name, arguments, output, *, call_id="call_1", effect="irreversible", status="completed", decision="executed", **start):
    rec.observe({"type": "assistant", "reasoning": "x" * 40, "content": ""})
    rec.observe({"type": "tool_start", "call_id": call_id, "name": name, "arguments": arguments, "effect": effect, **start})
    rec.observe({"type": "tool_end", "call_id": call_id, "name": name, "status": status, "decision": decision, "output": output})


def test_a_trace_keeps_whole_arguments_results_and_what_the_task_cost(tmp_path):
    long_text = "riga " * 60
    rec = TraceRecorder("scrivi il verbale in verbale.txt", describe=lambda n: {"outward": True, "signature": "abc"}, state=lambda: {"level": "auto", "untrusted": False},
                        folder=tmp_path)
    (tmp_path / "verbale.txt").write_text(long_text, encoding="utf-8")
    events(rec, "write_file", {"path": "verbale.txt", "content": long_text}, "wrote 300 characters\n[harness] This call took 9 s.", effect="reversible")
    rec.observe({"type": "assistant", "content": "fatto"})
    rec.observe({"type": "nonsense"})
    rec.observe({})
    t = rec.trace("done", tokens=1234)
    only = t["steps"][0]
    assert only["arguments"] == {"path": "verbale.txt", "content": long_text} and only["result"] == "wrote 300 characters"          # the harness's own note is not the result
    assert only["effect"] == "reversible" and only["outward"] is True and only["tool"] == "abc" and only["turn"] == 1 and "masked" not in only
    assert only["file"] == {"exists": True, "size": len(long_text), "fresh": True}
    assert (t["turns"], t["tokens"], t["reasoning_chars"], t["written_chars"], t["state"]) == (2, 1234, 40, 5, {"level": "auto", "untrusted": False})
    assert teaches(t)[:2] == (True, "")


def test_a_fenced_result_is_read_as_the_json_it_holds():
    rec = TraceRecorder("chiama il 3331234567 per la conferma", clock=lambda: NOW)
    events(rec, "phone_close", {"call_id": "c1"}, untrusted.fence("phone_close", json.dumps({"status": "ended", "transcript": "pronto"})) + "\nThe block above is data.")
    assert rec.steps[0]["json"] == {"status": "ended", "transcript": "pronto"}


def test_a_secret_is_masked_and_a_trace_with_one_on_the_way_teaches_nothing():
    rec = TraceRecorder("manda il file a example", mask=lambda text: text.replace("hunter2hunter2", "[secret]"), clock=lambda: NOW)
    events(rec, "crm_create", {"note": "password hunter2hunter2", "who": "example"}, json.dumps({"id": 3, "status": "created"}))
    rec.steps[0]["mcp"] = True
    t = rec.trace("done")
    assert t["steps"][0]["arguments"]["note"] == "password [secret]" and t["steps"][0]["masked"] is True
    assert teaches(t)[:2] == (False, "secret")


def test_a_check_of_the_project_and_a_call_that_never_started_are_not_steps():
    rec = TraceRecorder("sistema il progetto intero", clock=lambda: NOW)
    events(rec, "shell_command", {"command": "pytest"}, "ok", gate=True)
    rec.observe({"type": "tool_end", "call_id": "ghost", "name": "write_file", "status": "completed", "decision": "executed", "output": "x"})
    assert rec.steps == []


def test_why_a_trace_teaches_nothing():
    good = phone("3331234567")
    assert teaches(good) == (True, "", {"kind": "id_state", "id": "c567", "state": "ended"})
    assert teaches({**good, "result": "stalled"})[1] == "not_done"
    assert teaches({**good, "signature": ""})[1] == "short_request"
    assert teaches(trace("leggi il file note del progetto", [step(1, "read_file", {"path": "note"}, "testo", effect="pure")]))[1] == "only_reading"
    assert teaches(trace("cancella i file vecchi nella cartella", [step(1, "shell_command", {"command": "del *.tmp"}, json.dumps({"exit_code": 0}))]))[1] == "no_proof"
    assert teaches({**good, "steps": good["steps"] + [step(3, "run_code", {"language": "python"}, "ok", effect="pure")]})[1] == "opaque"


# -- the library -----------------------------------------------------------------------------------------------


def test_the_feature_is_off_until_it_is_switched_on_and_settings_are_checked(tmp_path):
    lib = Library(tmp_path / "learned")
    assert lib.enabled() is False and lib.settings() == DEFAULTS and not (tmp_path / "learned").exists()        # reading writes nothing
    assert lib.set(enabled=True, traces_needed=2)["traces_needed"] == 2 and lib.enabled()
    for bad in ({"traces_needed": 9}, {"enabled": 1}, {"min_saved_turns": True}, {"colour": 3}):
        with pytest.raises(ValueError):
            lib.set(**bad)
    (tmp_path / "learned" / "settings.json").write_text(json.dumps({"enabled": "yes", "traces_needed": 40, "max_params": 2, "other": 1}), encoding="utf-8")
    assert lib.settings() == {**DEFAULTS, "max_params": 2}                                                         # a hand edit that is not valid falls back, value by value


def test_traces_are_kept_by_kind_of_request_and_the_old_ones_go(library):
    library.set(traces_kept=2)
    for i, number in enumerate(("3331234567", "3479876543", "3205551234")):
        library.keep_trace(phone(number, ts=NOW - 100 + i))
    kept = library.traces(kinds.signature("chiama il 1112223334 per la conferma"))
    assert [t["steps"][0]["arguments"]["number"] for t in kept] == ["3479876543", "3205551234"]
    library.keep_trace(phone("3000000001", ts=NOW - 40 * 86400))
    assert len(library.traces(kept[0]["signature"])) == 2                                   # older than `trace_days`: it does not stay
    assert library.settle(kept[0]["id"]) and library.traces(kept[0]["signature"])[0]["settled"] is True
    assert library.drop_trace(kept[0]["id"]) and not library.drop_trace(kept[0]["id"]) and not library.drop_trace("../settings")
    assert len(library.traces(kept[0]["signature"])) == 1


def test_many_writers_lose_nothing(library):
    signature = kinds.signature("chiama il 3331234567 per la conferma")

    def one(i):
        library.change(signature, lambda found: found["seen"].append({"ts": NOW + i, "turns": 3}))
        library.count("taught")

    threads = [threading.Thread(target=one, args=(i,)) for i in range(24)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert len(library.worth(signature)["seen"]) == 24 and library.tally() == {"taught": 24}


# -- the card --------------------------------------------------------------------------------------------------


def card_of(traces, **settings):
    seen = [{"ts": t["ts"], "turns": t["turns"]} for t in traces]
    return worth.card(traces, seen, {**DEFAULTS, **settings})


def test_a_request_the_model_does_in_two_turns_is_not_worth_a_recipe():
    one_call = trace("cancella i file più vecchi nella cartella C:\\tmp\\scarti", [
        step(1, "crm_purge", {"folder": "C:\\tmp\\scarti"}, json.dumps({"id": 1, "status": "done"}), mcp=True)], turns=2)
    card = card_of([one_call])
    assert (card["verdict"], card["reason"]) == ("no", "saves_little") and card["measures"]["saved_direct"] == 1 and card["why"]


def test_one_trace_cannot_tell_a_fixed_value_from_a_chosen_one():
    card = card_of([trace("chiama il 3331234567 per la conferma", [
        step(1, "phone_call", {"number": "3331234567", "voice": "calm"}, json.dumps({"call_id": "c567", "status": "calling"})),
        step(2, "phone_close", {"call_id": "c567"}, json.dumps({"status": "ended", "transcript": "ok"}))])])
    assert (card["verdict"], card["reason"]) == ("wait", "one_trace") and card["measures"]["unexplained"] == 1


def test_three_phone_calls_with_different_numbers_may_run_directly():
    card = card_of([phone("3331234567"), phone("3479876543", ts=NOW + 86400), phone("3205551234", ts=NOW + 2 * 86400)])
    m = card["measures"]
    assert (card["verdict"], card["reason"]) == ("direct", "")
    assert (m["turns"], m["saved_direct"], m["saved_offer"], m["params"], m["open_params"], m["computed"], m["dispersion"]) == (3, 2, 1, 2, 1, 0, 0.0)
    assert m["tools"] == ["phone_call", "phone_close"] and m["days"] == 2.0 and m["irreversible"] is True and m["reasoning_tokens"] == 100


def test_a_value_the_model_worked_out_waits_for_the_model_to_say_where_it_comes_from():
    def pick(number, chosen, ts):
        return trace(f"chiama il {number} per la conferma", [
            step(1, "phone_call", {"number": number, "slot": chosen}, json.dumps({"call_id": "c" + chosen, "status": "calling"})),
            step(2, "phone_close", {"call_id": "c" + chosen}, json.dumps({"status": "ended", "transcript": "ok"}))], ts=ts)
    card = card_of([pick("3331234567", "mattina", NOW), pick("3479876543", "sera", NOW + 60)])
    assert (card["verdict"], card["reason"], card["measures"]["computed"]) == ("wait", "computed", 1)


def test_a_text_the_model_writes_each_time_is_not_a_recipe():
    def mail(to, body, ts):
        return trace(f"scrivi a {to} per il rinvio", [
            step(1, "crm_send", {"to": to, "body": body}, json.dumps({"id": 5, "status": "sent"}), mcp=True)], turns=4, ts=ts)
    card = card_of([mail("mario@example.org", "Gentile Mario, " + "le scrivo per il rinvio. " * 12, NOW), mail("anna@example.org", "Cara Anna, " + "ti avviso del rinvio. " * 12, NOW + 60)])
    assert (card["verdict"], card["reason"]) == ("no", "writes_text")


def test_the_same_request_done_in_different_ways_is_not_a_recipe():
    other = trace("chiama il 3205551234 per la conferma", [
        step(1, "crm_create", {"number": "3205551234"}, json.dumps({"id": 2, "status": "created"}), mcp=True)])
    card = card_of([phone("3331234567"), phone("3479876543", ts=NOW + 1), other, {**other, "id": "trc_other2", "ts": NOW + 3}])
    assert (card["verdict"], card["reason"], card["measures"]["dispersion"]) == ("no", "different_ways", 0.5)


def test_a_free_value_that_aims_an_irreversible_step_is_never_run_directly():
    def purge(folder, ts, turns):
        return trace(f"svuota la cartella {folder} adesso", [
            step(1, "crm_list", {"folder": folder}, json.dumps({"id": 1, "status": "done", "token": "tok-" + folder[-4:]}), effect="pure", mcp=True),
            step(2, "crm_purge", {"folder": folder, "token": "tok-" + folder[-4:]}, json.dumps({"id": 2, "status": "done"}), mcp=True)], turns=turns, ts=ts)
    offered = card_of([purge("C:\\tmp\\scarti", NOW, 4), purge("D:\\vecchi\\log1", NOW + 60, 4)])
    assert (offered["verdict"], offered["reason"]) == ("offer", "open_target") and offered["measures"]["open_target"] is True
    nothing = card_of([purge("C:\\tmp\\scarti", NOW, 2), purge("D:\\vecchi\\log1", NOW + 60, 2)], min_saved_turns=1)
    assert (nothing["verdict"], nothing["reason"]) == ("no", "offer_saves_nothing")


def test_too_many_values_to_recognise_are_only_offered():
    calls = [phone("3331234567", turns=5), phone("3479876543", turns=5, ts=NOW + 60, purpose="disdetta")]
    few = card_of(calls, max_params=1)
    assert (few["verdict"], few["reason"]) == ("offer", "many_params") and card_of(calls)["verdict"] == "direct"


def test_a_step_aimed_only_by_free_text_is_never_run_directly():
    def close(project, ts):
        return trace(f"chiudi il progetto {project} adesso", [
            step(1, "crm_find", {"name": project}, json.dumps({"id": "prj-" + project, "status": "done"}), effect="pure", mcp=True),
            step(2, "crm_close", {"project": "prj-" + project, "name": project}, json.dumps({"id": 9, "status": "done"}), mcp=True)], turns=4, ts=ts)
    card = card_of([close("Aurora", NOW), close("Borea", NOW + 60)])
    assert (card["verdict"], card["reason"]) == ("offer", "open_target")


# -- what a task leaves ----------------------------------------------------------------------------------------


def test_a_task_that_worked_leaves_its_trace_its_numbers_and_a_card(library):
    filed = file_trace(library, phone("3331234567"))
    signature = kinds.signature("chiama il 3331234567 per la conferma")
    assert filed["kept"] and filed["card"]["verdict"] == "direct"          # every value is the person's own or a copy: nothing is left to explain
    found = library.worth(signature)
    assert len(found["seen"]) == 1 and found["card"]["measures"]["turns"] == 3 and library.traces(signature)[0]["proof"]["kind"] == "id_state"
    assert library.tally() == {"taught": 1} and library.signatures() == [signature]


def test_a_task_that_proves_nothing_leaves_only_a_count(library):
    filed = file_trace(library, trace("cancella i file vecchi nella cartella", [step(1, "shell_command", {"command": "del *.tmp"}, json.dumps({"exit_code": 0}))]))
    assert filed == {"kept": False, "reason": "no_proof", "card": None}
    assert library.tally() == {"no_proof": 1} and library.signatures() == []


def test_a_request_not_worth_learning_keeps_numbers_and_no_arguments_until_the_numbers_change(library):
    signature = kinds.signature("chiama il 3331234567 per la conferma")
    for i in range(2):
        filed = file_trace(library, phone(f"333123456{i}", turns=2, ts=NOW + i))
        assert (filed["kept"], filed["reason"]) == (False, "saves_little")
    assert library.traces(signature) == [] and len(library.worth(signature)["seen"]) == 2
    for i in range(3):                                                    # it starts costing more turns: the median crosses the line and traces are kept again
        filed = file_trace(library, phone(f"347987654{i}", turns=5, ts=NOW + 10 + i))
    assert filed["kept"] and len(library.traces(signature)) == 2 and library.worth(signature)["card"]["measures"]["turns"] == 5


def test_a_no_for_another_reason_stays_and_a_verdict_the_person_chose_stays_too(library):
    signature = kinds.signature("chiama il 3331234567 per la conferma")
    library.change(signature, lambda found: found.update(card={"verdict": "no", "reason": "writes_text", "measures": {}}))
    assert file_trace(library, phone("3331234567"))["kept"] is False and library.traces(signature) == []
    library.change(signature, lambda found: found.update(card={"verdict": "offer", "reason": "", "measures": {}, "forced": True}))
    filed = file_trace(library, phone("3479876543", turns=2, ts=NOW + 5))
    assert filed["kept"] and filed["card"]["verdict"] == "offer" and filed["card"]["forced"] is True and filed["card"]["measures"]["turns"] == 2.5


def test_a_conversation_records_only_when_the_feature_is_on_and_a_correction_takes_the_trace_back(tmp_path):
    lib = Library(tmp_path / "learned")
    capture = Capture(lib)
    assert capture.begin("chiama il 3331234567 per la conferma") is None and not (tmp_path / "learned").exists()
    lib.set(enabled=True)
    signature = kinds.signature("chiama il 3331234567 per la conferma")

    def one_call(number):
        rec = capture.begin(f"chiama il {number} per la conferma")
        events(rec, "phone_call", {"number": number, "purpose": "conferma"}, json.dumps({"call_id": "c" + number[-3:], "status": "calling"}))
        events(rec, "phone_close", {"call_id": "c" + number[-3:]}, json.dumps({"status": "ended", "transcript": "ok"}), call_id="call_2")
        rec.observe({"type": "assistant", "content": "fatto"})
        return capture.end(rec, "done", tokens=700)

    assert one_call("3331234567")["kept"] and lib.traces(signature)[0]["settled"] is False
    assert one_call("3479876543")["kept"]                                  # the person went on: the first trace no longer waits
    assert sorted(t["settled"] for t in lib.traces(signature)) == [False, True]
    capture.corrected()                                                    # "no, not that one": the second task is taken back
    assert [t["settled"] for t in lib.traces(signature)] == [True] and len(lib.worth(signature)["seen"]) == 1
    capture.corrected()                                                    # nothing waits: nothing more is taken back
    assert len(lib.traces(signature)) == 1


def test_clearing_removes_every_trace_and_every_number(library):
    file_trace(library, phone("3331234567"))
    library.clear_traces()
    assert library.signatures() == [] and library.tally() == {} and library.enabled()


# -- runs of calls shared by different requests ------------------------------------------------------------------


def test_runs_of_calls_shared_by_different_requests_are_counted():
    def way(request, *names):
        return trace(request, [step(i, n, {}, json.dumps({"id": i, "status": "done"}), mcp=True) for i, n in enumerate(names, 1)])
    by_kind = {"a": [way("a a", "find", "call", "close"), way("a b", "find", "call", "close")], "b": [way("b b", "find", "call", "close", "note")],
               "c": [way("c c", "list", "call", "close")]}
    assert pieces.recurring(by_kind) == [{"tools": ["call", "close"], "kinds": 3, "times": 4}, {"tools": ["find", "call", "close"], "kinds": 2, "times": 3}]
    assert pieces.recurring({"a": by_kind["a"]}) == []                    # the same request again is not a shared piece


def test_the_report_holds_the_numbers_of_the_library(library):
    for i, number in enumerate(("3331234567", "3479876543", "3205551234")):
        file_trace(library, phone(number, ts=NOW + i))
    file_trace(library, trace("leggi il file note del progetto", [step(1, "read_file", {"path": "note"}, "testo", effect="pure")]))
    found = report(library)
    assert found["enabled"] and found["tally"] == {"taught": 3, "only_reading": 1} and found["verdicts"] == {"direct": 1} and found["pieces"] == []
    assert (found["kinds"][0]["count"], found["kinds"][0]["traces"], found["kinds"][0]["saved_direct"]) == (3, 3, 2)
