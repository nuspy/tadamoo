"""The capabilities TaDaMoo developed for itself, one entry each (tadamoo/selfmade.py reads this file and says what an entry holds).
A program writes it: every change a study proposes carries its entry."""
CAPABILITIES = [
 {
  "id": "a2a",
  "what": "TaDaMoo talks to other agents over Agent2Agent (it asks the agents listed in a2a_agents.json) and is asked by them: its own A2A server takes tasks from clients that hold a key, on the networks and with the authorizations chosen in Settings > Network.",
  "when": "a task is better done by another agent that is listed, or an outside agent asks TaDaMoo to do one",
  "tools": [
   "ask_a2a_agent"
  ],
  "limit": ""
 },
 {
  "id": "outbox",
  "what": "TaDaMoo leaves a message for Buddy, an outside agent that reads it by polling: POST /api/outbox on this server with from and text (from this PC, no key). The message stays in outbox.json until Buddy confirms it. It has no tool of its own: it is done with code.",
  "when": "something must reach Buddy when it next polls, and Buddy cannot be called",
  "tools": [
   "run_code"
  ],
  "limit": ""
 }
]
