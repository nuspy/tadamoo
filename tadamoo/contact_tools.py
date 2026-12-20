"""The contacts tools: what the agent reads and writes in the person's Contacts (tadamoo/contacts.py), the same file the Contacts tab shows
and the phone tools read. They are there whether or not phone calls are on.

Saving a contact grants nothing: a contact has no permission it was not given in the tab, and the tools never set groups, permissions, voice
prints or the mark "this is me". Removing one cannot be undone, so that call asks like any change that cannot be taken back."""
from __future__ import annotations

from typing import Any, Dict, List

from tadamoo.contacts import ContactStore
from tadamoo.tools.registry import EffectClass

FOUND_MAX = 8


def _shown(c: Dict[str, Any]) -> Dict[str, Any]:
    return {"id": c["id"], "name": c["name"], "organization": c.get("organization", ""), "role": c.get("role", ""),
            "phones": [{"label": p.get("label", ""), "number": p["number"]} for p in c.get("phones") or []],
            "emails": [{"label": e.get("label", ""), "address": e.get("address", "")} for e in c.get("emails") or []]}


def register_contact_tools(registry: Any, contacts: ContactStore) -> None:
    def contact_find(query: str) -> Dict[str, Any]:
        found = contacts.find(query, limit=FOUND_MAX)
        return {"matches": [_shown(c) for c in found], "note": "" if found else "No contact matches: ask the user."}

    def contacts_add(name: str, phone: str = "", email: str = "", organization: str = "", role: str = "", notes: str = "") -> Dict[str, Any]:
        row = contacts.add_contact(name, organization=organization, role=role, phones=[{"number": phone}] if phone.strip() else [],
                                   emails=[{"address": email}] if email.strip() else [], relationship_notes=notes)
        return {**_shown(row), "note": "Saved in the person's Contacts (the Contacts tab)."}

    def contacts_update(id: str, name: str = "", phone: str = "", email: str = "", organization: str = "", role: str = "", notes: str = "") -> Dict[str, Any]:
        fields: Dict[str, Any] = {k: v for k, v in (("name", name), ("organization", organization), ("role", role), ("relationship_notes", notes)) if v.strip()}
        now = next((c for c in contacts.load()["contacts"] if c["id"] == id), None)
        if now is None:
            raise ValueError("No contact has that id: find it with contact_find.")
        if phone.strip():
            fields["phones"] = [{"number": phone, "label": (now.get("phones") or [{}])[0].get("label", "")}] + list((now.get("phones") or [])[1:])      # the first number is the one changed
        if email.strip():
            fields["emails"] = [{"address": email, "label": (now.get("emails") or [{}])[0].get("label", "")}] + list((now.get("emails") or [])[1:])
        if not fields:
            raise ValueError("Say what to change: name, phone, email, organization, role or notes.")
        contacts.update_contact(id, **fields)
        return {**_shown(next(c for c in contacts.load()["contacts"] if c["id"] == id)), "note": "Changed in the person's Contacts."}

    def contacts_remove(id: str) -> Dict[str, Any]:
        now = next((c for c in contacts.load()["contacts"] if c["id"] == id), None)
        if now is None:
            raise ValueError("No contact has that id: find it with contact_find.")
        contacts.remove_contact(id)
        return {"removed": now["name"], "note": "Removed from the person's Contacts. It cannot be brought back."}

    text = {"type": "string"}
    obj = lambda props, req: {"type": "object", "properties": props, "required": req}      # noqa: E731
    fields: Dict[str, Any] = {"name": {"type": "string", "description": "The contact's name, as the user said it"},
                              "phone": {"type": "string", "description": "A phone number, with the country code if the user gave one"},
                              "email": {"type": "string", "description": "An email address"}, "organization": text, "role": text,
                              "notes": {"type": "string", "description": "Who this is to the user, in their words"}}
    registry.register("contact_find", "Looks up the user's contacts by name or organization and returns their id, phone numbers and emails. Use it when the user names a person they have saved, "
                      "and before changing or removing a contact.", obj({"query": {"type": "string", "description": "The name or organization to look for"}}, ["query"]), EffectClass.PURE, contact_find)
    registry.register("contacts_add", "Saves a person in the user's Contacts (the Contacts tab of TaDaMoo): the name and what the user gave of phone, email, organization, role and notes. "
                      "Use it whenever the user asks to add someone to their contacts: never write a file instead. Look with contact_find first, so the same person is not saved twice.",
                      obj(fields, ["name"]), EffectClass.REVERSIBLE, contacts_add)
    registry.register("contacts_update", "Changes a contact of the user (by the id contact_find gives): only the fields given are changed; a phone or an email given replaces the first one saved.",
                      obj({"id": {"type": "string", "description": "The contact's id, from contact_find"}, **fields}, ["id"]), EffectClass.REVERSIBLE, contacts_update)
    registry.register("contacts_remove", "Removes a contact of the user for good (by the id contact_find gives). Use it only when the user asks to delete that contact.",
                      obj({"id": {"type": "string", "description": "The contact's id, from contact_find"}}, ["id"]), EffectClass.IRREVERSIBLE, contacts_remove)


__all__: List[str] = ["register_contact_tools"]
