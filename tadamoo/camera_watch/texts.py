"""What the alarm says, by language: to the emergency service, to the owner, and the deterrent lines used when the settings list none.

Languages without an entry of their own use English. The address and the situation are the person's own words, written in the call's language."""
from __future__ import annotations

from typing import Dict, List

EMERGENCY = {
    "hu": {"alert": "Automatikus riasztás: a lakás biztonsági kamerája személyeket észlelt a lakásban. {situation}Cím: {address}. Kérem, azonnal küldjenek rendőrséget",
           "repeat": "Ismétlem: automatikus riasztás, személyek vannak a lakásban. Cím: {address}. Kérem, küldjenek rendőrséget",
           "bye": "Köszönöm, viszontlátásra"},
    "it": {"alert": "Allarme automatico: la telecamera di sicurezza ha rilevato persone dentro casa. {situation}Indirizzo: {address}. Vi prego di inviare subito una pattuglia",
           "repeat": "Ripeto: allarme automatico, ci sono persone in casa. Indirizzo: {address}. Vi prego di inviare una pattuglia",
           "bye": "Grazie, arrivederci"},
    "en": {"alert": "Automatic alarm: the home's security camera has detected people inside the flat. {situation}Address: {address}. Please send the police at once",
           "repeat": "I repeat: automatic alarm, there are people in the flat. Address: {address}. Please send the police",
           "bye": "Thank you, goodbye"},
}

OWNER = {
    "it": {"alert": "Attenzione: la telecamera ha rilevato persone in casa. {police}Controlla l'applicazione", "police_done": "Ho chiamato i soccorsi. ",
           "police_failed": "La chiamata ai soccorsi non è andata a buon fine. ", "bye": "Arrivederci"},
    "hu": {"alert": "Figyelem: a kamera személyeket észlelt a lakásban. {police}Nézze meg az alkalmazást", "police_done": "Értesítettem a rendőrséget. ",
           "police_failed": "A rendőrség értesítése nem sikerült. ", "bye": "Viszontlátásra"},
    "en": {"alert": "Attention: the camera has detected people in the home. {police}Check the app", "police_done": "I called the emergency service. ",
           "police_failed": "The call to the emergency service did not go through. ", "bye": "Goodbye"},
}

DETERRENT: Dict[str, List[str]] = {
    "hu": ["A rendőrséget értesítettük.", "A rendőrség hamarosan megérkezik.", "Ön magánterületen tartózkodik.", "A következmények súlyosak lesznek."],
    "it": ["La polizia è stata avvisata.", "La polizia sta per arrivare.", "Siete in una proprietà privata.", "Le conseguenze saranno gravi."],
    "en": ["The police have been called.", "The police are about to arrive.", "You are on private property.", "The consequences will be serious."],
}


def pick(table: Dict[str, dict] | Dict[str, list], language: str):
    return table.get(language) or table["en"]


def emergency(language: str, address: str, situation: str) -> Dict[str, str]:
    t = pick(EMERGENCY, language)
    sit = situation.strip().rstrip(".")
    sit = f"{sit}. " if sit else ""
    return {k: v.format(address=address, situation=sit) for k, v in t.items()}


def owner(language: str, police: str) -> Dict[str, str]:
    """`police` is "done", "failed" or "" for a call that was not made."""
    t = pick(OWNER, language)
    note = {"done": t["police_done"], "failed": t["police_failed"]}.get(police, "")
    return {"alert": t["alert"].format(police=note), "bye": t["bye"]}


def deterrent(language: str) -> List[str]:
    return list(pick(DETERRENT, language))
