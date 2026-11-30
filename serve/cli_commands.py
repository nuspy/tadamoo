"""The commands that start with a slash, carried out for the terminal (`tadamoo`, and a line that starts with the prefix): what the Chat's message box does with them
(serve/web/slash.js), done here from the conversation's record and answered as lines of text, so that the terminal has only to print them.

`run` answers `{"lines": [...], "send": text or None, "action": None, "value": None}`: the lines are printed; `send` is a message for the model (a command that is a
request, or the text that follows `/plan`); `action` is what only the terminal can do (`new_session`, `copy`, `export`, `switch`) with its `value`."""
from __future__ import annotations

import time
from typing import Any, Callable, Dict, List, Optional

from serve.agent_runs import RunError
from tadamoo import slash_catalog as sc
from tadamoo.rag.choice import parse_command as rag_command

WAIT_S = 180.0


def same_folder(a: Any, b: Any) -> bool:
    """Two paths of one folder, whatever the case, the slash or a closing one."""
    norm = lambda p: str(p or "").replace("\\", "/").rstrip("/").lower()
    return bool(norm(a)) and norm(a) == norm(b)


class CliCommands:
    def __init__(self, sessions: Callable[[], Any], inference: Callable[[], Any], plans: Optional[Callable[[], List[Dict[str, Any]]]] = None,
                 skills: Optional[Callable[[], List[Dict[str, Any]]]] = None, personal: Optional[Callable[[], List[Dict[str, Any]]]] = None,
                 model: Optional[Callable[[], str]] = None) -> None:
        self.sessions, self.inference, self.plans, self.skills, self.personal, self.model = sessions, inference, plans, skills, personal, model

    # -- the list the terminal draws its menu from --------------------------------------------------------------------------------------------

    def listing(self, lang: str = "it") -> Dict[str, Any]:
        lang = sc.lang_of(lang)
        skills = []
        for s in (self.skills() if self.skills else []):
            name = str(s.get("name") or "")
            if name and sc.find(name.lower()) is None:
                skills.append({"name": name, "alias": [], "args": "", "kind": "skill", "text": str(s.get("description") or "")[:200], "id": str(s.get("id") or name)})
        return {"lang": lang, "commands": sc.commands(lang), "skills": skills}

    # -- one line -----------------------------------------------------------------------------------------------------------------------------

    def run(self, sid: str, line: Any, lang: str = "it") -> Dict[str, Any]:
        lang = sc.lang_of(lang)
        text = str(line or "").strip()
        if not text.startswith("/"):
            raise RunError("A command starts with a slash.", "bad_command")
        word, _, rest = text[1:].partition(" ")
        word, rest = word.lower(), rest.strip()
        name = sc.find(word)
        if name is None:
            skill = next((s for s in (self.skills() if self.skills else []) if str(s.get("name") or "").lower() == word), None)
            if skill is not None:
                return self._out(send=sc.skill_prompt(str(skill.get("id") or skill.get("name")), rest))
            return {**self._out([sc.words(lang, "unknown", word)]), "unknown": True}
        kind = sc.COMMANDS[name][2]
        return getattr(self, "_k_" + kind)(sid, name, rest, lang)

    @staticmethod
    def _out(lines: Optional[List[str]] = None, send: Optional[str] = None, action: Optional[str] = None, value: Any = None) -> Dict[str, Any]:
        return {"lines": lines or [], "send": send, "action": action, "value": value}

    def _say(self, lang: str, it: str, en: str) -> str:
        return it if lang == "it" else en

    # -- the kinds ----------------------------------------------------------------------------------------------------------------------------

    def _k_help(self, sid: str, name: str, rest: str, lang: str) -> Dict[str, Any]:
        lines = []
        for c in sc.commands(lang):
            names = " ".join("/" + n for n in [c["name"], *c["alias"]])
            lines.append(f"{names}{(' ' + c['args']) if c['args'] else ''}  -  {c['text']}")
        skills = self.listing(lang)["skills"]
        if skills:
            lines.append(self._say(lang, "Skill trovate su questo PC:", "Skills found on this PC:"))
            lines += [f"/{s['name']}  -  {s['text']}" for s in skills]
        return self._out(lines)

    def _k_new_session(self, sid: str, name: str, rest: str, lang: str) -> Dict[str, Any]:
        return self._out([self._say(lang, "Nuova conversazione.", "New conversation.")], action="new_session")

    def _k_model(self, sid: str, name: str, rest: str, lang: str) -> Dict[str, Any]:
        try:
            model = self.model() if self.model else ""
        except Exception:
            model = ""
        return self._out([self._say(lang, f"Modello: {model}", f"Model: {model}") if model else self._say(lang, "Nessun modello caricato.", "No model is loaded.")])

    def _k_effort(self, sid: str, name: str, rest: str, lang: str) -> Dict[str, Any]:
        mgr = self.sessions()
        if not rest:
            now = mgr.get(sid).get("effort") or ""
            return self._out([self._say(lang, f"Ragionamento: {now or 'alto (predefinito)'}. Scrivi /effort none|low|medium|high|xhigh|max|auto per cambiarlo.",
                                        f"Thinking: {now or 'high (default)'}. Write /effort none|low|medium|high|xhigh|max|auto to change it.")])
        want = rest.lower()
        if want not in sc.EFFORT_NAMES:
            return self._out([self._say(lang, "Livelli: none, low, medium, high, xhigh, max, auto.", "Levels: none, low, medium, high, xhigh, max, auto.")])
        level = sc.EFFORT_NAMES[want]
        mgr.set_effort(sid, level)
        return self._out([self._say(lang, f"Ragionamento: {level or 'alto (predefinito)'}", f"Thinking: {level or 'high (default)'}")])

    def _k_mode(self, sid: str, name: str, rest: str, lang: str) -> Dict[str, Any]:
        mgr = self.sessions()
        if not rest:
            return self._out([self._say(lang, f"Modalità: {mgr.get(sid).get('mode')}. Scrivi /mode plan|read|ask|auto per cambiarla.", f"Mode: {mgr.get(sid).get('mode')}. Write /mode plan|read|ask|auto to change it.")])
        want = sc.MODE_NAMES.get(rest.lower())
        if want is None:
            return self._out([self._say(lang, "Modalità: plan, read, ask, auto.", "Modes: plan, read, ask, auto.")])
        mgr.set_mode(sid, want)
        return self._out([self._say(lang, f"Modalità: {want}", f"Mode: {want}")])

    def _k_plan(self, sid: str, name: str, rest: str, lang: str) -> Dict[str, Any]:
        self.sessions().set_mode(sid, "plan")
        return self._out([self._say(lang, "Modalità: plan", "Mode: plan")], send=rest or None)

    def _k_settings(self, sid: str, name: str, rest: str, lang: str) -> Dict[str, Any]:
        got = self.inference().get("session", sid)
        lines = [self._say(lang, f"Profilo: {got['profile'].get('name') or 'Machine Default'}", f"Profile: {got['profile'].get('name') or 'Machine Default'}")]
        for f in got.get("fields") or []:
            mark = "" if f.get("from") == "profile" else self._say(lang, "  (modificato qui)", "  (changed here)")
            lines.append(f"  {f['key']}: {'-' if f.get('value') is None else f['value']}{mark}")
        lines.append(self._say(lang, "Funzioni:", "Functions:"))
        for f in got.get("functions") or []:
            mark = "" if f.get("from") == "profile" else self._say(lang, "  (modificato qui)", "  (changed here)")
            lines.append(f"  {f['label'][lang]}: {f['value'] if f.get('value') else '-'}{mark}")
        return self._out(lines)

    def _k_slash(self, sid: str, name: str, rest: str, lang: str) -> Dict[str, Any]:
        mgr = self.sessions()
        before = max([e.get("seq", 0) for e in mgr.events(sid, 0).get("events", [])] or [0])
        cid = mgr.slash(sid, name, rest)["id"]
        end = time.monotonic() + WAIT_S
        while time.monotonic() < end:
            for e in mgr.events(sid, before).get("events", []):
                if e.get("event") == "command" and e.get("id") == cid:
                    if not e.get("ok"):
                        return self._out([sc.words(lang, "error", e.get("error") or "")])
                    return self._out(sc.render(name, e.get("data") or {}, lang))
            time.sleep(0.2)
        return self._out([sc.words(lang, "error", self._say(lang, "nessuna risposta", "no answer"))])

    def _k_ask(self, sid: str, name: str, rest: str, lang: str) -> Dict[str, Any]:
        if name == "research" and not rest:
            return self._out([self._say(lang, "Scrivi la domanda: /research <domanda>", "Write the question: /research <question>")])
        return self._out(send=sc.ASK[name](rest))

    def _k_council(self, sid: str, name: str, rest: str, lang: str) -> Dict[str, Any]:
        if not rest:
            return self._out([self._say(lang, "Scrivi la domanda: /council <domanda>", "Write the question: /council <question>")])
        return self._out(send="/council " + rest)

    def _k_rag(self, sid: str, name: str, rest: str, lang: str) -> Dict[str, Any]:
        asked = rag_command("/rag " + rest if rest else "/rag")
        if asked is None:
            return self._out([self._say(lang, "Uso: /rag [nome | off [nome]]", "Use: /rag [name | off [name]]")])
        return self._out(self.sessions().rag_lines(sid, *asked))

    def _k_rename(self, sid: str, name: str, rest: str, lang: str) -> Dict[str, Any]:
        if not rest:
            return self._out([self._say(lang, "Scrivi il nome: /rename <nome>", "Write the name: /rename <name>")])
        self.sessions().rename(sid, rest)
        return self._out([self._say(lang, f"Rinominata: {rest}", f"Renamed: {rest}")])

    def _k_branch(self, sid: str, name: str, rest: str, lang: str) -> Dict[str, Any]:
        mgr = self.sessions()
        turns = int(mgr.history(sid).get("turns") or 0)
        if turns < 1:
            return self._out([self._say(lang, "Non c'è ancora niente da copiare.", "There is nothing to copy yet.")])
        child = mgr.branch(sid, turns)
        return self._out([self._say(lang, "Ramo creato: la conversazione è questa.", "Branch made: this is the conversation now.")], action="switch", value=child["id"])

    def _k_resume(self, sid: str, name: str, rest: str, lang: str) -> Dict[str, Any]:
        """The conversations of this conversation's folder, newest use first (`/resume all`: of every folder); a number moves to one, and the terminal
        shows its history. Only a conversation with something said in it is listed, and the open one."""
        here = str(self.sessions().get(sid).get("workspace") or "")
        everywhere = rest.strip().lower() == "all"
        rows = [r for r in self.sessions().view().get("sessions", [])
                if r.get("state") != "closed" and not r.get("ask_only") and (r["id"] == sid or r.get("turns"))
                and (everywhere or same_folder(r.get("workspace"), here))]
        rows.sort(key=lambda r: r.get("updated") or 0, reverse=True)
        rows = rows[:20]
        if rest.isdigit() and 1 <= int(rest) <= len(rows):
            chosen = rows[int(rest) - 1]
            return self._out([self._say(lang, f"Conversazione: {chosen.get('title') or chosen['id']}", f"Conversation: {chosen.get('title') or chosen['id']}")], action="resume", value=chosen["id"])
        if not rows:
            return self._out([self._say(lang, "Nessun'altra conversazione.", "No other conversation.")])
        lines = []
        for i, r in enumerate(rows, 1):
            when = time.strftime("%d/%m %H:%M", time.localtime(r.get("updated") or 0))
            where = f"  [{r.get('workspace')}]" if everywhere else ""
            lines.append(f"{i}. {r.get('title') or r['id']}  ({when}, {self._say(lang, 'turni', 'turns')} {r.get('turns') or 0}){where}" + ("  *" if r["id"] == sid else ""))
        return self._out(lines + [self._say(lang, "Scrivi /resume <numero> per passare a una, /resume all per quelle di tutte le cartelle.",
                                            "Write /resume <number> to move to one, /resume all for those of every folder.")])

    def _k_stop(self, sid: str, name: str, rest: str, lang: str) -> Dict[str, Any]:
        self.sessions().cancel(sid)
        return self._out([self._say(lang, "Fermata.", "Stopped.")])

    def _k_plans(self, sid: str, name: str, rest: str, lang: str) -> Dict[str, Any]:
        rows = self.plans() if self.plans else []
        return self._out([f"{r.get('plan_id')}  {r.get('title')}  [{r.get('state') or ''}]" for r in rows] or [self._say(lang, "Nessun piano.", "No plan.")])

    def _k_skills(self, sid: str, name: str, rest: str, lang: str) -> Dict[str, Any]:
        rows = self.personal() if self.personal else []
        return self._out([f"{r.get('slug') or r.get('id')}  -  {r.get('name') or ''}  {r.get('description') or ''}".rstrip() for r in rows]
                         or [self._say(lang, "Nessuna skill personale.", "No personal skill.")])

    def _k_copy(self, sid: str, name: str, rest: str, lang: str) -> Dict[str, Any]:
        answers = [m["content"] for m in self.sessions().history(sid).get("messages", []) if m.get("role") == "assistant" and isinstance(m.get("content"), str) and m["content"].strip()]
        n = max(1, int(rest)) if rest.isdigit() else 1
        if n > len(answers):
            return self._out([self._say(lang, "Non c'è una risposta da copiare.", "There is no answer to copy.")])
        return self._out([self._say(lang, "Copiata negli appunti.", "Copied to the clipboard.")], action="copy", value=answers[-n])

    def _k_export(self, sid: str, name: str, rest: str, lang: str) -> Dict[str, Any]:
        parts = []
        for m in self.sessions().history(sid).get("messages", []):
            if m.get("role") in ("user", "assistant") and isinstance(m.get("content"), str) and m["content"].strip():
                parts.append(("[" + m["role"] + "]\n") + m["content"].strip())
        if not parts:
            return self._out([self._say(lang, "La conversazione è vuota.", "The conversation is empty.")])
        return self._out(action="export", value="\n\n".join(parts) + "\n")
