"""Learn a Skill: TaDaMoo watches what the person does on the PC while they explain it, and with them turns it into a skill (docs/plans/learn_a_skill/README.md).

- `events`: where a recording lives and the format of its log (one JSON object per line, the time in seconds from the start);
- `keys`: how the keys typed become one text event per field, never the keys of a password;
- `recorder`: the process that watches (Windows hooks and UI Automation) and shows the red indicator; it runs in the person's own session;
- `manager`: what the server uses to start, pause, mark and stop it, and to read the state."""
