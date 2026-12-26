"""What TaDaMoo's agent does with the calls the parsers hand on: a call cut anywhere never runs with part of its arguments, and a tool's
name written slightly wrong still reaches the agent, which mends it."""
import json
import unittest

from serve.tests.test_cut_calls import ARGS, TOOLS, whole_calls
from serve.dialects.mistral5 import Mistral5
from tadamoo.client import _is_json_text


class CutCallsInTheAgent(unittest.TestCase):
    def test_a_cut_call_never_runs_with_part_of_its_arguments(self):
        for dialect, reply in whole_calls():
            for n in range(1, len(reply)):
                parser = dialect.parser(False, TOOLS)
                events = parser.feed(reply[:n])
                events += parser.finish(capped=True) if dialect.capped_finish else parser.finish()
                if any(e.kind == "tool_call" for e in events):
                    continue
                raw = "".join(e.text for e in events if e.kind == "tool_args")
                if _is_json_text(raw):              # what tadamoo/client.py keeps of a reply that was cut
                    self.assertEqual(json.loads(raw), ARGS, (type(dialect).__name__, reply[max(0, n - 30):n]))

    def names(self, written):
        parser = Mistral5().parser(False, [dict(TOOLS[0], name="write_file")])
        reply = "[TOOL_CALLS]" + written + "[ARGS]" + json.dumps(ARGS)
        for tag in Mistral5().marked_controls:
            reply = reply.replace(tag, Mistral5().control_mark(tag))
        return [e.call.name for e in parser.feed(reply) + parser.finish() if e.kind == "tool_call"]

    def test_a_name_slightly_wrong_reaches_the_agent_and_an_invented_one_does_not(self):
        for written in ("write_file", "write-file", "writeFile"):
            self.assertEqual(self.names(written), [written])
        self.assertEqual(self.names("open_the_door"), [])


if __name__ == "__main__":
    unittest.main()
