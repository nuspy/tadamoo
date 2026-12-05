"""Which queue items are checked by tests that already existed (and run in the ordinary suites), so that the map cannot rot: test_queue_map.py fails if one of these files goes away or
loses its tests. `run_queue.py` runs them too, after the tests written for the queue.

Key: the item as the queue named it. Value: the test files (relative to the repository) that check what it asked for, with a note on what they cover.
The web pages are driven in a real headless browser on a test server (the *_page.py files launch their *_dom_check.js scripts); the others use the stand-ins of their suites."""

MAPPED = {
    "daytime 8 (agent in an editor over ACP)": ["tests/test_acp.py", "tests/test_acp_client.py", "tests/test_acp_interop.py"],
    "daytime 34 (control secret, cookie, the agent's curl refused)": ["tests/test_page_secret.py", "serve/tests/test_control_secret_option.py", "serve/tests/test_security.py"],
    "daytime 35 (phone keys: expiry and the mode limit)": ["serve/tests/test_phone_limits.py"],
    "daytime 72 (case study E3, no model needed)": ["tests/test_cases_runs.py", "tests/test_cases_core.py"],
    "1 November (orders found in a text ask; Rule of Two; background jobs)": ["tests/test_instruction_gate.py", "tests/test_rule_of_two.py", "tests/test_background_jobs.py"],
    "7 and 8 November, 14 November: the plans page (palette, drag, zoom, layout, parameters, kinds of step)": [
        "serve/tests/test_plankinds_page.py", "serve/tests/test_plan_zoom_page.py", "serve/tests/test_plan_layout_page.py", "serve/tests/test_plan_params_page.py", "serve/tests/test_plans_page.py"],
    "14 November: inference settings per conversation and per plan": ["serve/tests/test_inference_page.py"],
    "14 November: skills (install, remove, turn on and off, /install-skill)": ["serve/tests/test_skills_page.py", "serve/tests/test_connectors_page.py"],
    "14 November: the / and @ list of the message box": ["serve/tests/test_mention_page.py"],
    "14 November: messages between conversations (the bubbles)": ["serve/tests/test_peer_page.py"],
    "14 November: MCP apps": ["serve/tests/test_mcpapp_page.py", "tests/test_mcp_apps_session.py"],
    "14 November: addresses for a person on another device": ["serve/tests/test_netaddr_page.py"],
    "15 November: the Required actions tab": ["serve/tests/test_actions_page.py"],
    "14 November: tasks": ["serve/tests/test_tasks_page.py"],
    "22 November: update with merge": ["serve/tests/test_updatemerge_page.py", "tests/test_skills_update_merge.py"],
    "16 November: what the chat shows of reasoning and actions": ["serve/tests/test_chat_display.py"],
    "daytime 17 (working copies of a folder, apply, long paths)": ["tests/test_worktrees.py"],
    "daytime 19 (an MCP server with OAuth: sign in, renew, forget)": ["tests/test_mcp_oauth.py", "tests/test_mcp_auth_api.py"],
}
