"""The player of a skill learned by watching (tadamoo/learn): `from tadamoo_learn import play; play(PLAN, params)`.

It goes through the steps of the plan with the harness's own tools: the desktop ones (computer_*) for a program, the browser ones (browser_*) for a page, and it passes from one set to the
other by itself as the steps do. An element is found again by its name and role (never by where it was); a step is checked against what it should have caused (the window or page that
should come up) and when the check fails or an element is not found the skill stops and asks, it does not guess. A value in the vault is typed through the tool that resolves it, so the
player never holds it. In an assisted run each value is shown before it is typed and the person can correct it; a button marked to be pressed by the person is not pressed by the player."""
import ast
import csv
import datetime as _dt
import io
import json
import re
import time

TEXT = {
    "it": {"stopped": "Fermata dalla persona.", "no_window": "Non vedo il programma «{app}» ({title}). Aprilo, poi scegli.", "no_element": "Non trovo «{name}» ({role}). Mettilo in vista, poi scegli.",
           "unexpected": "Dopo «{step}» mi aspettavo {what}, ma non lo vedo. Che faccio?", "retry": "Riprova", "skip": "Salta il passo", "stop": "Ferma", "go": "Continua",
           "ok": "Sì, scrivilo", "fix": "No, correggi", "show": "Sto per scrivere «{value}» nel campo «{field}».", "fixed_to": "Che valore scrivo al suo posto?",
           "waiting": "Aspetto {s} secondi: {what}.", "press": "Premi tu «{name}»: non lo premo io.", "pressed": "Premuto?", "done_btn": "Fatto", "secret_ask": "Password per il campo «{field}»?", "loop": "Riga {i} di {n}: {row}",
           "count": "Controllo: righe inserite {done}, righe lette {read}.", "count_bad": "Il numero di righe inserite ({done}) non è quello delle righe lette ({read}).", "end": "Fatto. {n} passi.",
           "corrections": "Correzioni fatte da te: {items}", "no_rows": "Non ho trovato righe in «{source}».", "unreadable": "Non riesco a leggere i valori da «{source}»: {why}",
           "page": "la pagina {url}", "window": "la finestra «{title}»", "no_browser": "Non so quale pagina aprire per «{step}»: apri la pagina e riprova."},
    "en": {"stopped": "Stopped by the person.", "no_window": "I cannot see the program “{app}” ({title}). Open it, then choose.", "no_element": "I cannot find “{name}” ({role}). Bring it into view, then choose.",
           "unexpected": "After “{step}” I expected {what}, but I do not see it. What do I do?", "retry": "Try again", "skip": "Skip the step", "stop": "Stop", "go": "Go on",
           "ok": "Yes, type it", "fix": "No, correct it", "show": "I am about to type “{value}” in the field “{field}”.", "fixed_to": "What value do I type instead?",
           "waiting": "Waiting {s} seconds: {what}.", "press": "Press “{name}” yourself: I do not press it.", "pressed": "Pressed?", "done_btn": "Done", "secret_ask": "Password for the field “{field}”?", "loop": "Row {i} of {n}: {row}",
           "count": "Check: rows entered {done}, rows read {read}.", "count_bad": "The number of rows entered ({done}) is not the number of rows read ({read}).", "end": "Done. {n} steps.",
           "corrections": "Corrections you made: {items}", "no_rows": "I found no rows in “{source}”.", "unreadable": "I cannot read the values from “{source}”: {why}",
           "page": "the page {url}", "window": "the window “{title}”", "no_browser": "I do not know which page to open for “{step}”: open the page and try again."},
}
WIN = re.compile(r"^\[(\d+)\] ('(?:[^'\\]|\\.)*'|\"(?:[^\"\\]|\\.)*\") - (.+?) - (\d+)x(\d+) at (-?\d+),(-?\d+)(.*)$")
NODE = re.compile(r"^(\s*)\[(\d+)\] (\S+) ('(?:[^'\\]|\\.)*'|\"(?:[^\"\\]|\\.)*\")((?: \([^)]*\))?)( \[disabled\])?(?: value=('(?:[^'\\]|\\.)*'|\"(?:[^\"\\]|\\.)*\"))?")
ITEM = re.compile(r'^\[(\d+)\] (\S+) "(.*?)"(.*)$')
EDITS = ("edit", "textfield", "textbox", "text_field", "text field", "searchfield", "textarea", "combobox", "pane", "document")
WEB_KINDS = {"textbox": ("input", "textarea"), "searchbox": ("input",), "button": ("button",), "link": ("link",), "checkbox": ("checkbox",), "radio": ("input", "radio"),
             "combobox": ("select",), "listbox": ("select",), "option": ("select",), "menuitem": ("button", "link"), "tab": ("button", "link")}
WEB_KEYS = {"enter": "Enter", "tab": "Tab", "esc": "Escape", "escape": "Escape", "backspace": "Backspace", "up": "ArrowUp", "down": "ArrowDown", "left": "ArrowLeft", "right": "ArrowRight", "space": "Space"}
DATE_FORMS = ("%d/%m/%Y", "%Y-%m-%d", "%d.%m.%Y", "%d-%m-%Y")


class Stop(Exception):
    """The person stopped the skill."""


def _lit(text):
    try:
        return ast.literal_eval(text)
    except (ValueError, SyntaxError):
        return text.strip("'\"")


def _norm(s):
    return re.sub(r"\s+", " ", str(s or "").strip().lower())


def _app(s):
    return re.sub(r"\.exe$", "", _norm(s))


def parse_windows(text):
    out = []
    for line in str(text).splitlines():
        m = WIN.match(line.strip())
        if m:
            out.append({"id": int(m.group(1)), "title": _lit(m.group(2)), "app": m.group(3), "front": "in front" in m.group(8)})
    return out


def parse_tree(text):
    """[{n, role, name, depth, value, rect, enabled}] from computer_ui_tree."""
    out = []
    for line in str(text).splitlines():
        m = NODE.match(line)
        if m:
            box = re.search(r"\((\d+)x(\d+) at (-?\d+),(-?\d+)\)", m.group(5) or "")
            out.append({"n": int(m.group(2)), "role": m.group(3).lower(), "name": _lit(m.group(4)), "depth": len(m.group(1)) // 2, "enabled": not m.group(6), "value": _lit(m.group(7)) if m.group(7) else "",
                        "rect": tuple(int(x) for x in box.groups()) if box else None})
    return out


def parse_items(text):
    """[{ref, kind, name, line}] from browser_open / browser_read."""
    out = []
    for line in str(text).splitlines():
        m = ITEM.match(line.strip())
        if m:
            out.append({"ref": int(m.group(1)), "kind": m.group(2).lower(), "name": m.group(3), "rest": m.group(4)})
    return out


def find_node(nodes, target):
    """The node of the tree a target describes: a field by its label (the field that follows the text with that name) or by its own name, anything else by name and role.
    Returns the node, or None when there is none; raises ValueError when more than one fits equally (the caller asks)."""
    name, label, role = _norm(target.get("name")), _norm(target.get("label")), _norm(target.get("role"))
    field = role in EDITS or bool(label)
    named = [n for n in nodes if name and _norm(n["name"]) == name]
    if field:
        direct = [n for n in named if n["role"] in EDITS[:8] and n["role"] not in ("pane", "document")]
        if len(direct) == 1:
            return direct[0]
        for i, n in enumerate(nodes):
            if label and _norm(n["name"]) in (label, name) and n not in direct:                 # the text of the label: its field is the one beside it, or the next one
                after = [m for m in nodes[i + 1:i + 6] if m["role"] in EDITS and _norm(m["name"]) != label]
                beside = [m for m in after if n["rect"] and m["rect"] and abs(m["rect"][3] - n["rect"][3]) <= 12 and m["rect"][2] >= n["rect"][2]]
                if beside or after:
                    return (beside or after)[0]
        if len(direct) > 1:
            raise ValueError("ambiguous")
    exact = [n for n in named if not role or n["role"] == role or n["role"] in ("pane", "text", "statictext") or role in ("pane", "text")]
    if len(exact) == 1:
        return exact[0]
    if len(exact) > 1:
        enabled = [n for n in exact if n["enabled"]]
        if len(enabled) == 1:
            return enabled[0]
        raise ValueError("ambiguous")
    return named[0] if len(named) == 1 else None


def find_item(items, target):
    """The element of a page a target describes: its name and the kind that goes with its role."""
    name, role = _norm(target.get("name")), _norm(target.get("role"))
    kinds = WEB_KINDS.get(role, ())
    named = [i for i in items if name and _norm(i["name"]) == name]
    fit = [i for i in named if not kinds or i["kind"] in kinds]
    pick = fit or named
    if len(pick) == 1:
        return pick[0]
    if len(pick) > 1:
        raise ValueError("ambiguous")
    return None


def default_io():
    import tadamoo_skill as sdk

    class Io:
        tool = staticmethod(sdk.tool)
        ask = staticmethod(sdk.ask)
        say = staticmethod(sdk.say)
        ai = staticmethod(sdk.ai)
    return Io


class Player:
    def __init__(self, plan, params, io, sleep=time.sleep):
        self.plan, self.params, self.io, self.sleep = plan, dict(params or {}), io, sleep
        self.t = TEXT[plan.get("lang") if plan.get("lang") in TEXT else "it"]
        self.assisted = bool(self.params.get("assisted", True))
        self.cur = {}
        self.scalars = {}
        self.rows = {}
        self.url = ""
        self.mode = "desktop"
        self.steps_done = 0
        self.corrections = []
        self.clip = None

    # ---- asking
    def ask(self, question, options):
        answer = self.io.ask(question, options)
        if answer == self.t["stop"]:
            raise Stop()
        return answer

    def tool(self, name, **args):
        return self.io.tool(name, **args)

    # ---- the values
    def read_source(self, path, what):
        """The text of a photo, scan or document, by the harness's reader."""
        try:
            return str(self.tool("read_document", path=path, format="text"))
        except Exception as e:
            raise RuntimeError(self.t["unreadable"].format(source=path, why=str(e)[:200]))

    def ai_rows(self, text, columns, source):
        prompt = ("From this text, extract the rows of the list as a JSON array of objects with exactly these keys: " + ", ".join(columns) + ". One object per row, in the order they appear. "
                  "Answer with the JSON only.\n\n{text}")
        raw = str(self.io.ai(prompt, text=text))
        match = re.search(r"\[.*\]", raw, re.S)
        try:
            rows = json.loads(match.group(0)) if match else []
        except ValueError:
            rows = []
        out = [{c: str(r.get(c, "")) for c in columns} for r in rows if isinstance(r, dict)]
        if not out:
            raise RuntimeError(self.t["no_rows"].format(source=source))
        return out

    def file_rows(self, path, columns):
        raw = open(path, encoding="utf-8-sig", newline="").read()
        dialect = csv.Sniffer().sniff(raw[:2000], delimiters=";,\t") if raw.strip() else csv.excel
        data = list(csv.reader(io.StringIO(raw), dialect))
        if not data:
            raise RuntimeError(self.t["no_rows"].format(source=path))
        header = [_norm(h) for h in data[0]]
        names = [_norm(self.plan["variables"][c].get("label")) for c in columns]
        if all(n in header for n in names):
            idx, body = [header.index(n) for n in names], data[1:]
        else:
            idx, body = list(range(len(columns))), data[1:] if data[0] and not any(c.strip() == (self.plan["variables"][columns[0]].get("example") or "") for c in data[0]) else data
        return [{c: (row[i].strip() if i < len(row) else "") for c, i in zip(columns, idx)} for row in body if any(x.strip() for x in row)]

    def prepare(self):
        for item in self.plan["inputs"]:
            param = item.get("param")
            if item["type"] == "list":
                cols = [c for c in item["columns"]]
                value = self.params.get(param)
                if item["source"] == "ask":
                    rows = []
                    for line in str(value or "").splitlines():
                        if line.strip():
                            cells = [x.strip() for x in re.split(r"[;\t]", line)] if len(cols) > 1 else [line.strip()]
                            rows.append({c: (cells[i] if i < len(cells) else "") for i, c in enumerate(cols)})
                elif item["source"] == "photo":
                    rows = self.ai_rows(self.read_source(value, "photo"), [self.plan["variables"][c]["label"] for c in cols], value)
                    rows = [{c: r[self.plan["variables"][c]["label"]] for c in cols} for r in rows]
                elif str(value).lower().endswith((".csv", ".tsv", ".txt")):
                    rows = self.file_rows(value, cols)
                else:                                                   # a spreadsheet or any other document: read like a photo, by the harness's reader
                    rows = self.ai_rows(self.read_source(value, "file"), [self.plan["variables"][c]["label"] for c in cols], value)
                    rows = [{c: r[self.plan["variables"][c]["label"]] for c in cols} for r in rows]
                if not rows:
                    raise RuntimeError(self.t["no_rows"].format(source=str(value)[:60]))
                self.rows[item["loop"]] = rows
            else:
                name, src = item["name"], item["source"]
                if src == "ask":
                    self.scalars[name] = str(self.params.get(param, ""))
                elif src in ("photo", "file"):
                    text = self.read_source(self.params.get(param), src)
                    self.scalars[name] = str(self.io.ai("From this text give only the value of «{what}», nothing else.\n\n{text}", what=self.plan["variables"][name]["label"], text=text)).strip()
                elif src == "clipboard":
                    self.scalars[name] = str(self.tool("computer_clipboard_get")).strip()

    def value_of(self, name):
        if name in self.cur:
            return self.cur[name]
        v = self.plan["variables"].get(name, {})
        src = v.get("source")
        if src == "fixed":
            return v.get("example", "")
        if src == "rule":
            return self.apply_rule(v)
        return self.scalars.get(name, v.get("example", ""))

    def apply_rule(self, v):
        rule = _norm(v.get("rule"))
        if rule in ("oggi", "today"):
            for form in DATE_FORMS:
                try:
                    _dt.datetime.strptime(v.get("example", ""), form)
                    return _dt.date.today().strftime(form)
                except ValueError:
                    continue
            return _dt.date.today().isoformat()
        return str(self.io.ai("Apply this rule and answer with the value only, no explanation.\nRule: {rule}\nExample seen when it was learned: {example}\nValues now: {values}",
                              rule=v.get("rule"), example=v.get("example"), values={**self.scalars, **self.cur})).strip()

    # ---- the desktop
    def windows(self):
        return parse_windows(self.tool("computer_list_windows"))

    def find_window(self, step):
        app, title = _app(step.get("app")), _norm(step.get("title"))
        found = [w for w in self.windows() if _app(w["app"]) == app]
        exact = [w for w in found if _norm(w["title"]) == title]
        return (exact or [w for w in found if title and title in _norm(w["title"])] or found or [None])[0]

    def do_window(self, step):
        if step.get("browser"):
            return                                                      # a page is handled by the browser tools: its address comes in the steps
        while True:
            w = self.find_window(step)
            if w:
                self.tool("computer_focus_window", window=w["id"])
                return
            answer = self.ask(self.t["no_window"].format(app=step.get("app"), title=step.get("title")), [self.t["retry"], self.t["skip"], self.t["stop"]])
            if answer == self.t["skip"]:
                return

    def tree(self, target):
        wins = self.windows()
        win = next((w for w in wins if _app(w["app"]) == _app(target.get("app")) and (not target.get("win") or _norm(target["win"]) == _norm(w["title"]))), None) \
            or next((w for w in wins if _app(w["app"]) == _app(target.get("app"))), None)
        args = {"limit": 400}
        if win:
            args["window"] = win["id"]
        return parse_tree(self.tool("computer_ui_tree", **args))

    def locate(self, step):
        """The tree node (desktop) or page item (browser) of a step's target; asks when it is missing or ambiguous."""
        target = step["target"]
        while True:
            try:
                found = find_item(parse_items(self.tool("browser_read", contains=target.get("name") or "")), target) if target.get("web") else find_node(self.tree(target), target)
            except ValueError:
                found = False
            if found:
                return found
            what = self.t["no_element"].format(name=target.get("name") or target.get("label") or "?", role=target.get("role") or "?")
            answer = self.ask(what, [self.t["retry"], self.t["skip"], self.t["stop"]])
            if answer == self.t["skip"]:
                return None

    # ---- a step
    def expect(self, step):
        want = step.get("expect") or {}
        if not want:
            return
        for _ in range(16):
            if want.get("window") and any(_norm(want["window"]) in _norm(w["title"]) for w in self.windows()):
                return
            if want.get("page"):
                shown = str(self.tool("browser_read", limit=1))
                m = re.search(r"^URL: (\S+)", shown, re.M)
                if m and m.group(1).rstrip("/") == want["page"].rstrip("/"):
                    self.url = m.group(1)
                    return
            self.sleep(0.5)
        what = self.t["window"].format(title=want["window"]) if want.get("window") else self.t["page"].format(url=want.get("page"))
        self.ask(self.t["unexpected"].format(step=step.get("text"), what=what), [self.t["go"], self.t["stop"]])

    def press_by_person(self, step):
        name = (step.get("target") or {}).get("name") or step.get("key") or ""
        self.io.say(self.t["press"].format(name=name))
        if step.get("expect"):
            self.expect(step)
        else:
            self.ask(self.t["pressed"], [self.t["done_btn"], self.t["stop"]])

    def type_value(self, step, text, secret=False):
        target = step.get("target") or {}
        node = self.locate(step) if (target.get("name") or target.get("label")) else None
        if target.get("web"):
            if node is None:
                return
            self.tool("browser_type", ref=node["ref"], text=text)
        elif node is not None and step.get("focus") == "click":
            self.tool("computer_type_text", text=text, element=node["n"])
        else:
            self.tool("computer_type_text", text=text)

    def do_step(self, step):
        if step.get("enabled") is False:
            return
        kind = step["kind"]
        if kind == "window":
            self.mode = "web" if step.get("browser") else "desktop"
            self.do_window(step)
        elif kind == "goto":
            self.mode, self.url = "web", step["url"]
            self.tool("browser_open", url=step["url"])
        elif kind == "click":
            self.mode = "web" if (step.get("target") or {}).get("web") else "desktop"
            if step.get("confirm"):
                return self.press_by_person(step)
            node = self.locate(step)
            if node is None:
                return
            if (step["target"] or {}).get("web"):
                self.tool("browser_click", ref=node["ref"])
            else:
                self.tool("computer_click", element=node["n"], **({"double": True} if step.get("count", 1) > 1 else {}))
        elif kind == "type":
            self.mode = "web" if (step.get("target") or {}).get("web") else "desktop"
            value = self.value_of(step["var"]) if step.get("var") else step.get("value", "")
            if step.get("var") and value == "" and self.plan["variables"].get(step["var"], {}).get("skip_if_empty"):
                return                                                  # the person said: if it is empty, leave it
            field = (step.get("target") or {}).get("label") or (step.get("target") or {}).get("name") or ""
            if self.assisted and step.get("var"):
                if self.ask(self.t["show"].format(value=value, field=field), [self.t["ok"], self.t["fix"], self.t["stop"]]) == self.t["fix"]:
                    fixed = self.io.ask(self.t["fixed_to"], [])
                    self.corrections.append(f"{field}: {value} -> {fixed}")
                    value = str(fixed)
            self.type_value(step, value)
        elif kind == "secret":
            self.mode = "web" if (step.get("target") or {}).get("web") else "desktop"
            vault = (step.get("secret") or {}).get("vault")
            field = (step.get("target") or {}).get("label") or (step.get("target") or {}).get("name") or ""
            if vault and vault != "ask" and "." not in vault:
                vault += ".password"                                    # the vault fills {{vault:ENTRY.FIELD}}: a name alone is the entry's password
            text = "{{vault:" + vault + "}}" if vault and vault != "ask" else str(self.io.ask(self.t["secret_ask"].format(field=field), []))
            self.type_value(step, text, secret=True)
        elif kind == "key":
            if step.get("confirm"):
                return self.press_by_person(step)
            key = str(step.get("key") or "")
            if self.mode == "web" and key.lower() in WEB_KEYS:
                self.tool("browser_press", key=WEB_KEYS[key.lower()])
            else:
                self.tool("computer_key", combo=key.title() if "+" not in key else "+".join(p.title() for p in key.split("+")))
        elif kind == "wait":
            self.io.say(self.t["waiting"].format(what=step.get("what") or "", s=step.get("seconds") or 1))
            self.sleep(float(step.get("seconds") or 1))
        self.steps_done += 1
        self.expect(step)

    def run_steps(self, steps):
        for step in steps:
            if step["kind"] == "loop":
                self.run_loop(step)
            else:
                self.do_step(step)

    def run_loop(self, loop):
        rows = self.rows.get(loop["id"]) or []
        done = 0
        for i, row in enumerate(rows, 1):
            self.cur = dict(row)
            self.io.say(self.t["loop"].format(i=i, n=len(rows), row="; ".join(str(v) for v in row.values())))
            self.run_steps(loop["body"])
            done += 1
        self.cur = {}
        if any(c.get("loop") == loop["id"] for c in self.plan.get("checks", [])):
            if done == len(rows):
                self.io.say(self.t["count"].format(done=done, read=len(rows)))
            else:
                raise RuntimeError(self.t["count_bad"].format(done=done, read=len(rows)))

    def run(self):
        try:
            self.prepare()
            self.run_steps(self.plan["steps"])
        except Stop:
            return self.t["stopped"]
        text = self.t["end"].format(n=self.steps_done)
        if self.corrections:
            text += "\n" + self.t["corrections"].format(items="; ".join(self.corrections))
        return text


def play(plan, params, io=None, sleep=time.sleep):
    """Runs the plan with the skill's parameters (the harness's Params, or a dict) and returns what to tell the person."""
    return Player(plan, params.as_dict() if hasattr(params, "as_dict") else params, io or default_io(), sleep).run()
