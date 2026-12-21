"""What the recorder knows of a web page, from what Windows says about a browser window: the address in the address bar and, for an element of the page, its role and name as the
browser exposes them (the same role and name Agent Browser lists when it reads the page, which is how a replay finds the element again)."""
from __future__ import annotations

import re
from typing import Any, Dict, Optional

ROLES = {"Edit": "textbox", "Button": "button", "Hyperlink": "link", "CheckBox": "checkbox", "RadioButton": "radio", "ComboBox": "combobox", "List": "listbox", "ListItem": "option",
         "MenuItem": "menuitem", "TabItem": "tab", "Slider": "slider", "Spinner": "spinbutton", "Image": "img", "Text": "text", "Document": "document", "Group": "group",
         "DataItem": "row", "Table": "table", "Header": "columnheader", "ToolBar": "toolbar", "Menu": "menu", "Tab": "tablist", "Tree": "tree", "TreeItem": "treeitem"}
TITLE_SUFFIX = re.compile(r"\s+[-–—]\s+(Google Chrome|Microsoft\s.?Edge|Mozilla Firefox|Brave|Opera|Vivaldi)\s*$")
LOCAL = re.compile(r"^(localhost|127\.|\[::1\]|10\.|192\.168\.|172\.(1[6-9]|2\d|3[01])\.|[\w.-]+:\d+)")


def normalize_url(shown: str) -> str:
    """The address as the address bar shows it, with its scheme back: browsers hide `https://` (and `http://`), so a local or numeric address gets `http://` and the rest `https://`."""
    shown = (shown or "").strip()
    if not shown or " " in shown:
        return ""                                                        # text typed to search, not an address
    if "://" in shown or shown.startswith(("about:", "chrome:", "edge:", "file:", "data:")):
        return shown
    return ("http://" if LOCAL.match(shown) else "https://") + shown


def page(answer: Optional[Dict[str, Any]]) -> Dict[str, str]:
    """{url, title} from the probe's answer about a browser window, or {} when the address cannot be read."""
    if not answer:
        return {}
    url = normalize_url(str(answer.get("url") or ""))
    if not url:
        return {}
    return {"url": url, "title": TITLE_SUFFIX.sub("", str(answer.get("title") or ""))}


def element(el: Dict[str, Any]) -> Dict[str, str]:
    """An element of a page as a replay looks for it: the role (as Agent Browser names it), the accessible name, the id in the page when it has one."""
    role = ROLES.get(str(el.get("r") or ""), str(el.get("r") or "").lower())
    out = {"role": role, "name": str(el.get("n") or el.get("label") or "")}
    if el.get("id"):
        out["dom_id"] = str(el["id"])
    return out
