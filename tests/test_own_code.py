"""A change of TaDaMoo's own code is made, and installed, only with the person's yes, at the Auto level too (tadamoo/own_code.py)."""
import pytest

from tadamoo.own_code import watcher
from tadamoo.permissions import PermissionLevel, PermissionManager
from tadamoo.session import question_source, unattended_confirm
from tadamoo.tools.registry import EffectClass


@pytest.fixture
def home(tmp_path):
    own, ws = tmp_path / "program", tmp_path / "work"
    (own / "tadamoo").mkdir(parents=True), ws.mkdir()
    return own, ws


def test_what_changes_the_program_is_told_from_what_reads_or_uses_it(home):
    own, ws = home
    check, p = watcher([own, None], ws), str(own).replace("\\", "/")
    change = [("edit_file", {"path": f"{own}/tadamoo/a.py", "new": "x"}), ("write_file", {"path": "../program/new.py", "content": ""}),
              ("shell_command", {"command": f"echo x > {p}/a.py"}), ("shell_command", {"command": f"cd {p} && git commit -am x"}),
              ("shell_command", {"command": f"sed -i s/a/b/ {own}/a.py"}), ("run_code", {"language": "python", "code": f"open(r'{own}/a.py', 'w').write('x')"})]
    assert [check(*c) for c in change] == ["change"] * len(change)
    fine = [("read_file", {"path": f"{own}/a.py"}), ("write_file", {"path": "a.py", "content": f"see {own}/a.py"}), ("shell_command", {"command": f"git -v; ls {p}"}),
            ("shell_command", {"command": f"cat {p}/a.py | grep x 2>/dev/null"}), ("shell_command", {"command": f"python {p}/tools/report.py --all"}),
            ("run_code", {"language": "python", "code": f"print(open(r'{own}/a.py').read())"}), ("shell_command", {"command": "rm -rf build"})]
    assert [check(*c) for c in fine[:2] + fine[3:]] == [""] * (len(fine) - 1)
    assert check("shell_command", {"command": "python -m tadamoo.local_release run"}) == "install"
    assert check("run_code", {"language": "python", "code": "post('/api/self-limits/decide')"}) == "install"
    assert check("shell_command", {"command": "grep x tadamoo/local_release.py"}) == ""


def test_a_conversation_that_works_in_the_programs_folder_is_covered_too(home):
    own, _ = home
    check = watcher([own], own)
    assert check("edit_file", {"path": "tadamoo/a.py"}) == "change" and check("shell_command", {"command": "git checkout -- ."}) == "change"
    assert check("shell_command", {"command": "git status"}) == "" and check("shell_command", {"command": "pytest -q"}) == ""


def manager(home, level, answers):
    own, ws = home
    asked = []

    def confirm(tool, args):
        asked.append(args.get("own_code"))
        return answers.pop(0)
    m = PermissionManager(level=level, confirm_callback=confirm)
    m.own_code = watcher([own], ws)
    return m, asked


def test_at_auto_the_change_and_the_installation_are_each_asked_once_and_nothing_else_is(home):
    own, _ = home
    m, asked = manager(home, PermissionLevel.AUTO, [False, True, True])
    edit, run = ("edit_file", EffectClass.REVERSIBLE, {"path": f"{own}/a.py"}), ("shell_command", EffectClass.IRREVERSIBLE, {"command": "python -m tadamoo.local_release run"})
    ok, why = m.evaluate(*edit)
    assert not ok and "has not allowed it" in why
    assert m.evaluate(*edit)[0] and m.evaluate(*edit)[0] and m.evaluate(*run)[0] and m.evaluate(*run)[0]
    assert m.evaluate("shell_command", EffectClass.IRREVERSIBLE, {"command": "rm -rf /tmp/x"})[0]
    assert asked == ["change", "change", "install"]


def test_nobody_answers_in_the_persons_place(home):
    own, _ = home
    m = PermissionManager(level=PermissionLevel.AUTO)
    m.own_code = watcher([own], home[1])
    assert not m.evaluate("edit_file", EffectClass.REVERSIBLE, {"path": f"{own}/a.py"})[0]                # nobody to ask
    assert question_source({"kind": "permission", "tool": "edit_file", "own_code": "change"})["named"] == "own_code"      # left for the person where nobody watches
    board = []
    confirm = unattended_confirm(lambda tool, args: board.append(tool) or False)
    assert confirm("edit_file", {"path": "x"}) is True and confirm("edit_file", {"path": "x", "own_code": "change"}) is False and board == ["edit_file"]


def test_the_conversation_asks_in_words_the_page_can_say_in_its_language_and_takes_an_answer_given_later():
    from types import SimpleNamespace

    from tadamoo.session import Session
    asked, args = [], {"path": "a.py", "own_code": "change"}
    s = SimpleNamespace(_granted=[], _call_key=lambda tool, a: tool + str(sorted(a)), _ask=lambda payload: asked.append(payload) or "confirm")
    assert Session.permission_confirm(s, "edit_file", args) is True
    assert asked[0]["own_code"] == "change" and asked[0]["arguments"] == {"path": "a.py"} and [o["value"] for o in asked[0]["options"]] == ["confirm", "cancel"]
    s._granted, s._ask = [s._call_key("edit_file", {"path": "a.py"})], None           # left for the person where nobody watched, allowed since
    assert Session.permission_confirm(s, "edit_file", args) is True and s._granted == []
