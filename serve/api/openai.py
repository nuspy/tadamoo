"""OpenAI chat completion chunks, and their non-streaming collection.

`stream_options.include_usage` ends a stream with OpenAI's usage-only chunk (empty `choices`); a stream without it
also gets `usage` on its finish chunk, which Basalt's monitor and page read, where OpenAI sends none at all.
"""
from __future__ import annotations

import json
import time
import uuid
from contextlib import closing

from serve.api.logprobs import REQUEST_KEY as LOGPROBS_KEY, logprobs_part
from serve.frontend import Event
from serve.service import Service
from serve.api.repair import Repair, build_repair
from serve.api.structured import validated_json


def checked_return_progress(req: dict) -> bool:
    """llama.cpp's `return_progress`: true sends `prompt_progress` with the chunks of the prompt read; ValueError
    (a 400 before streaming) for anything but a boolean."""
    value = req.get("return_progress")
    if value is not None and not isinstance(value, bool):
        raise ValueError(f"return_progress: expected a boolean, not {value!r}")
    return bool(value) and bool(req.get("stream"))


def checked_n(req: dict) -> None:
    """`n`: this server answers one choice per request (the engine generates one sequence), so anything but 1 is a
    400 before streaming rather than a silently shorter reply."""
    n = req.get("n")
    if n is not None and (isinstance(n, bool) or not isinstance(n, int) or n != 1):
        raise ValueError(f"n: only 1 choice per request, not {n!r}")


def checked_stream_options(req: dict) -> bool:
    """`stream_options.include_usage`: True when the stream ends with OpenAI's usage-only chunk. A request that does
    not stream has no stream to end and is answered as if the flag were absent, as OpenAI ignores it without one.
    Other stream_options keys are ignored; ValueError (a 400 before streaming) for a value that is not an object or a
    boolean."""
    options = req.get("stream_options")
    if options is None:
        return False
    if not isinstance(options, dict):
        raise ValueError("stream_options: expected an object")
    usage = options.get("include_usage")
    if usage is None:
        return False
    if not isinstance(usage, bool):
        raise ValueError("stream_options.include_usage: expected a boolean")
    return usage and bool(req.get("stream"))


def finish_reason(finish: str) -> str:
    """`finish` (Service.run's done reason) as an OpenAI `finish_reason`: "length" is the token cap or the context
    room, and a stop, a cancel, an engine error and a client that left all read "stop", the only word OpenAI has."""
    return "length" if finish == "length" else "stop"


def openai_chunks(svc: Service, req: dict, ids, thinking, tools, max_new, cancel, force=None, session=None, live=None,
                  include_usage: bool = False, pin_session: bool = False, on_taken=None):
    cid, created = live.id if live else "chatcmpl-" + uuid.uuid4().hex[:24], int(time.time())
    model = svc.model

    want_lp = req.get(LOGPROBS_KEY) is not None
    # tokens' logprobs not yet sent with a chunk: the answer's (OpenAI's `content`), and Basalt's own
    # `reasoning_content` and `tool_calls` (per call index), each riding the next chunk
    lps: list[dict] = []
    lps_reasoning: list[dict] = []
    lps_tools: dict[int, list[dict]] = {}

    def chunk(delta, finish=None, *, heartbeat=False):
        choice = {"index": 0, "delta": delta, "finish_reason": finish}
        if want_lp and not heartbeat and (lps or lps_reasoning or lps_tools or delta.get("content") or finish):
            choice["logprobs"] = logprobs_part(lps, lps_reasoning, lps_tools)
            lps.clear()
            lps_reasoning.clear()
            lps_tools.clear()
        return {"id": cid, "object": "chat.completion.chunk", "created": created, "model": model,
                "choices": [choice]}

    progress = checked_return_progress(req)
    sent = None                                    # the last prompt_progress sent

    def progress_chunk(final=False):
        """llama.cpp's way: a chunk with an empty assistant delta that carries `prompt_progress`; None when it says
        nothing new.  `final`: the read is over, so processed is the whole prompt."""
        nonlocal sent
        p = svc.prompt_progress(None if ids is None else len(ids))
        if p is None or (final and p["processed"] == p["total"] and sent == p):
            return None
        if final:
            p = {**p, "processed": p["total"]}
        if p == sent:
            return None
        sent = p
        c = chunk({"role": "assistant", "content": None})
        c["prompt_progress"] = p
        return c

    yield chunk({"role": "assistant", "content": ""})
    reading = progress                             # the prompt is still being read
    calls = 0
    streamed = {}                                  # tool call id -> index, for calls sent piece by piece
    finished = set()                               # ... and the ones whose final tool_call came
    with closing(svc.run(ids, thinking, tools, max_new, req, cancel, force=force, session=session, live=live,
                         pin_session=pin_session, on_taken=on_taken,
                         stream_tools=bool(req.get("stream")))) as inference:
        for kind, x in inference:
            if reading and kind != "ping":
                reading = False                        # the first answer: the read is over
                c = progress_chunk(final=True)
                if c is not None:
                    yield c
            if kind == "ping":
                c = progress_chunk() if reading else None
                # An empty data event resets client idle timers. Keep buffered tokens with their eventual delta.
                if c is None and req.get("stream"):
                    c = chunk({}, heartbeat=True)
                yield c
            elif kind == "logprobs":
                channel, entry, index = x
                if channel == "content":
                    lps.append(entry)
                elif channel == "reasoning":
                    lps_reasoning.append(entry)
                else:
                    lps_tools.setdefault(index, []).append(entry)
            elif kind == "event":
                ev: Event = x
                if ev.kind == "reasoning" and ev.text:
                    yield chunk({"reasoning_content": ev.text})
                elif ev.kind == "content" and ev.text:
                    yield chunk({"content": ev.text})
                elif ev.kind == "tool_start":
                    streamed[ev.call.id] = calls
                    calls += 1
                    yield chunk({"tool_calls": [{"index": streamed[ev.call.id], "id": ev.call.id, "type": "function",
                                                 "function": {"name": ev.call.name, "arguments": ""}}]})
                elif ev.kind == "tool_args":
                    yield chunk({"tool_calls": [{"index": streamed[ev.call.id], "function": {"arguments": ev.text}}]})
                elif ev.kind == "tool_call" and ev.call.id in streamed:
                    finished.add(ev.call.id)
                elif ev.kind == "tool_call":
                    yield chunk({"tool_calls": [{"index": calls, "id": ev.call.id, "type": "function",
                                                 "function": {"name": ev.call.name,
                                                              "arguments": json.dumps(ev.call.arguments, ensure_ascii=False)}}]})
                    calls += 1
            else:
                # a call whose final tool_call never came was cut off: not "tool_calls"
                if lps or lps_reasoning or lps_tools:  # tokens whose text a stop string or the end held back
                    yield chunk({})
                whole = calls and streamed.keys() <= finished
                finish = "tool_calls" if whole and x["finish"] == "stop" else finish_reason(x["finish"])
                usage = {"prompt_tokens": len(ids), "completion_tokens": x["completion_tokens"],
                         "total_tokens": len(ids) + x["completion_tokens"],
                         # prompt tokens served from the conversation cache
                         "prompt_tokens_details": {"cached_tokens": min(x.get("reused") or 0, len(ids))},
                         # the completion tokens spent thinking, as /v1/responses reports them
                         "completion_tokens_details": {"reasoning_tokens": x.get("reasoning_tokens", 0)}}
                if x.get("reasoning_wrap_up"):              # the server closed the thinking: the budget or a loop
                    usage["completion_tokens_details"]["reasoning_wrap_up"] = x["reasoning_wrap_up"]
                last = chunk({}, finish)
                last["usage"] = None if include_usage else usage
                if x.get("timings"):
                    last["timings"] = x["timings"]          # llama.cpp's field: the speed its clients show
                if x.get("repeated"):
                    last["repeated"] = True                 # a "length" that was a loop: asking it to go on would write the loop again
                if x.get("answer_capped"):
                    last["answer_capped"] = True            # a "length" that is the request's max_answer_tokens
                if x.get("cache_slot"):
                    last["cache_slot"] = x["cache_slot"]    # "side" or "main": the kind of slot that served a request that chose one
                yield last
                if include_usage:                          # OpenAI's shape: the counts in a chunk of their own
                    yield {"id": cid, "object": "chat.completion.chunk", "created": created, "model": model,
                           "choices": [], "usage": usage}


def _is_json(text: str) -> bool:
    try:
        json.loads(text)
        return True
    except ValueError:
        return False


def openai_collect(chunks) -> dict:
    content: list[str] = []
    reasoning: list[str] = []
    append_content = content.append
    append_reasoning = reasoning.append
    by_index: dict = {}
    last = None
    lps = None                                     # the tokens' logprobs, when the request asked
    lps_reasoning: list[dict] = []
    lps_tools: dict[int, list[dict]] = {}
    for c in chunks:
        if c is None:                              # a heartbeat
            continue
        if (c.get("structured_output") or {}).get("discarded") is True:
            content.clear()                        # a rejected try: only the last one is the answer
            reasoning.clear()
            by_index.clear()
            continue
        ch = c["choices"][0]
        if "logprobs" in ch:
            part = ch["logprobs"]
            if lps is None:
                lps = []
            lps.extend(part["content"])
            rc = part.get("reasoning_content")
            if rc:
                lps_reasoning.extend(rc)
            tc_lps = part.get("tool_calls")
            if tc_lps:
                for t in tc_lps:
                    lps_tools.setdefault(t["index"], []).extend(t["content"])
        d = ch["delta"]
        text = d.get("content")
        if text:
            append_content(text)
        rtext = d.get("reasoning_content")
        if rtext:
            append_reasoning(rtext)
        tcs = d.get("tool_calls")
        if tcs:                                    # streamed calls arrive in pieces: merge them by index
            for tc in tcs:
                idx = tc.get("index", len(by_index))
                entry = by_index.get(idx)
                if entry is None:
                    entry = [None, [], []]
                    by_index[idx] = entry
                tc_id = tc.get("id")
                if tc_id:
                    entry[0] = tc_id
                fn = tc.get("function")
                if fn:
                    name = fn.get("name")
                    if name:
                        entry[1].append(name)
                    args = fn.get("arguments")
                    if args:
                        entry[2].append(args)
        last = c
    calls = []
    if by_index:
        for i in sorted(by_index):
            cid, names, args = by_index[i]
            calls.append({"id": cid, "type": "function",
                          "function": {"name": "".join(names), "arguments": "".join(args)}})
    finish = last["choices"][0].get("finish_reason") if last is not None else "stop"
    if finish != "tool_calls" and calls:
        calls = [c for c in calls if _is_json(c["function"]["arguments"])]   # a call the output ended inside
    msg = {"role": "assistant", "content": "".join(content) or None}
    reasoning_text = "".join(reasoning)
    if reasoning_text:
        msg["reasoning_content"] = reasoning_text
    if calls:
        msg["tool_calls"] = calls
    if last is None:
        return {"id": "", "object": "chat.completion", "created": 0, "model": "",
                "choices": [{"index": 0, "message": msg, "finish_reason": "stop",
                             **({"logprobs": logprobs_part(lps, lps_reasoning, lps_tools)} if lps is not None else {})}],
                "usage": {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0}}
    usage = last["usage"] if "usage" in last else {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0}
    out = {"id": last["id"], "object": "chat.completion", "created": last["created"], "model": last["model"],
           "choices": [{"index": 0, "message": msg, "finish_reason": finish or "stop",
                        **({"logprobs": logprobs_part(lps, lps_reasoning, lps_tools)} if lps is not None else {})}],
           "usage": usage}
    if last.get("timings"):
        out["timings"] = last["timings"]
    if last.get("structured_output"):
        out["structured_output"] = last["structured_output"]
    for key in ("long_answer", "repeated", "answer_capped", "cache_slot"):
        if last.get(key):
            out[key] = last[key]
    return out


STRUCTURED_RETRIES = 0              # extra tries after an answer that fails its JSON check: off unless a request asks
STRUCTURED_RETRIES_MAX = 5


def structured_retries(req: dict) -> int:
    """The request's `structured_retries` (0..5, default 0 = the engine's grammar is relied on); ValueError for anything else."""
    n = req.get("structured_retries", STRUCTURED_RETRIES)
    if isinstance(n, bool) or not isinstance(n, int) or not 0 <= n <= STRUCTURED_RETRIES_MAX:
        raise ValueError(f"structured_retries: a whole number 0..{STRUCTURED_RETRIES_MAX}, not {n!r}")
    return n


def retry_messages(messages: list[dict], bad: str, error: str, repair: Repair | None = None) -> list[dict]:
    """The conversation for the next try. An answer that was valid JSON (or had one plain syntax fault) and repeated
    nothing goes back as the assistant's turn, then one user message with the error and the one change it needs. A
    cut-off or repeating answer is never sent back, so a model that looped is not shown its loop again: only the error
    and where it broke are told."""
    repair = repair or build_repair(error, bad)
    return [*messages, *([{"role": "assistant", "content": bad}] if repair.resend else []),
            {"role": "user", "content": repair.message}]


def repair_note(repair: Repair) -> str:
    """Where a rejected answer broke and what it repeated, in a few words for the server window."""
    note = f"at {repair.path}"
    if repair.repeat:
        note += f", {repair.repeat['kind']} written {repair.repeat['count']} times"
    return note


def repeat_facts(repair: Repair) -> dict | None:
    """The worst repetition of a rejected answer, without the list of every position."""
    r = repair.repeat
    if not r:
        return None
    facts = {k: r[k] for k in ("text", "count", "path", "kind", "total")}
    if r["positions"]:
        facts["first"], facts["last"] = r["positions"][0], r["positions"][-1]
    return facts


def _chunk_of(base: dict, delta: dict, **extra) -> dict:
    return {"id": base["id"], "object": base["object"], "created": base["created"], "model": base["model"],
            "choices": [{"index": 0, "delta": delta, "finish_reason": None}], **extra}


def structured_retry_chunks(start, validator, retries: int, note=None, constrained: bool = False):
    """Hold each try's answer, validate it, and on a rejected answer start again with the error fed back (at most
    `retries` more times). `start(feedback)` gives a try's chunks: feedback is None first, then (rejected text, error,
    repair). Only the answer is held; reasoning chunks go to the client as they arrive. A rejected try is announced by
    a chunk with an empty delta and `structured_output.discarded`; the final chunk carries only the validated answer
    and says how many tries it took (`structured_output`).
    `note(kind, data, text)` is told each try's outcome ("attempt") and each repair message ("repair")."""
    from serve.api.structured import StructuredOutputError
    feedback, attempt, first, discarded = None, 0, None, []

    def stamp(chunk):                          # every chunk of the stream carries the first try's id and time
        return chunk if chunk["id"] == first["id"] else {**chunk, "id": first["id"], "created": first["created"]}

    while True:
        attempt += 1
        chunks = start(feedback)
        held, heartbeat = [], time.monotonic()
        try:
            for chunk in chunks:
                if chunk is not None:
                    delta = chunk["choices"][0]["delta"]
                    if first is None:
                        first = chunk
                        held.append(chunk)
                        yield chunk                                       # the role chunk opens the stream
                    elif delta.get("reasoning_content"):
                        yield stamp(_chunk_of(chunk, {"reasoning_content": delta["reasoning_content"]}))
                        rest = {k: v for k, v in delta.items() if k != "reasoning_content"}
                        if rest:
                            held.append({**chunk, "choices": [{**chunk["choices"][0], "delta": rest}]})
                    else:
                        held.append(chunk)
                if chunk is None or time.monotonic() - heartbeat >= 1:
                    heartbeat = time.monotonic()
                    yield None
        finally:
            chunks.close()
        result = openai_collect(held)
        choice = result["choices"][0]
        reply = choice["message"]["content"] or ""
        try:
            content = validated_json(reply, validator, choice["finish_reason"])
        except StructuredOutputError as e:
            retrying = attempt <= retries and choice["finish_reason"] == "stop"
            info = {"attempt": attempt, "ok": False, "error": str(e), "finish_reason": choice["finish_reason"],
                    "discarded": True, "retrying": retrying}
            if not retrying:
                if note:
                    note("attempt", info, "")
                yield stamp(_chunk_of(first, {}, structured_output={"attempt": attempt, "discarded": True,
                                                                    "reason": str(e), "retrying": False}))
                raise StructuredOutputError(f"{e} (after {attempt} tr{'y' if attempt == 1 else 'ies'})") from None
            repair = build_repair(str(e), reply)
            print(f"[server] structured output try {attempt} rejected ({e}; {repair_note(repair)}); trying again",
                  flush=True)
            if note:
                note("attempt", info, "")
                note("repair", {"attempt": attempt, "path": repair.path, "cut": repair.cut,
                                "valid_json": repair.valid_json, "resent": repair.resend, "repeated": repeat_facts(repair)}, repair.message)
            discarded.append({"attempt": attempt, "reason": str(e)})
            feedback = (reply, str(e), repair)
            yield stamp(_chunk_of(first, {}, structured_output={"attempt": attempt, "discarded": True,
                                                                "reason": str(e), "retrying": True}))
            continue
        if note:
            note("attempt", {"attempt": attempt, "ok": True, "error": None, "finish_reason": choice["finish_reason"],
                             "discarded": False, "retrying": False}, "")
        yield stamp(_chunk_of(held[-1], {"content": content}))
        facts = {"validated": True, "constrained": constrained, "attempts": attempt}
        if discarded:
            facts["discarded"] = discarded
        yield stamp({**held[-1], "structured_output": facts})
        return
