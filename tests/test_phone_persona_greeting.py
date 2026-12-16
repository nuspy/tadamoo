"""phone_call names who calls: the personality's name, that it is an AI, and on whose behalf; it can name another personality for one call; and a line the agent
says carries up to which words of the other side it was written for. A stand-in client records what is asked of it."""
from tadamoo.integrations import call_api_client, telephony_tools
from tadamoo.tools.registry import ToolRegistry


class Client:
    def __init__(self):
        self.placed, self.said, self.heard_calls = [], [], []

    def place_call(self, number, greeting, **kw):
        self.placed.append({"number": number, "greeting": greeting, **kw})
        return {"status": "calling", "call_id": "c1"}

    def say(self, call_id, text, final=False, reply_to=None):
        self.said.append((call_id, text, final, reply_to))
        return True

    def heard(self, call_id, after=-1, timeout_s=15.0):
        self.heard_calls.append(after)
        return {"text": "vado a Milano dai miei", "status": "active", "index": 4}


class Contacts:
    def __init__(self, owner=None):
        self.owner = owner

    def self_contact(self):
        return self.owner

    def match_phone(self, number):
        return None


def build(on_behalf_of="Andrea", assistant=None, contacts=None):
    client, registry = Client(), ToolRegistry()
    telephony_tools.register_phone_tools(registry, client, None, on_behalf_of, contacts=contacts, assistant=assistant)
    return client, registry


def test_the_greeting_says_who_calls_that_it_is_an_ai_and_on_whose_behalf():
    g = call_api_client.build_greeting("Andrea", "Vorrei chiederti del Natale.", "Shan")
    assert g == "Buongiorno, sono Shan, un assistente virtuale basato su intelligenza artificiale, e chiamo per conto di Andrea. Vorrei chiederti del Natale."
    assert call_api_client.has_ai_disclosure(g)
    assert "sono un assistente virtuale" in call_api_client.build_greeting("Andrea", "Perche'.")                  # no personality: the same greeting as before


def test_the_call_uses_the_personality_chosen_for_calls_and_names_it_in_the_greeting():
    client, registry = build(assistant=lambda slug: (slug or "shan", "Shan"))
    registry.get("phone_call").handler("+36301234567", "Vorrei chiederti come passi il Natale.")
    placed = client.placed[0]
    assert placed["persona"] == "shan" and "sono Shan," in placed["greeting"] and "per conto di Andrea" in placed["greeting"]


def test_a_task_can_name_another_personality_for_one_call():
    client, registry = build(assistant=lambda slug: (slug or "shan", {"maria": "Maria"}.get(slug, "Shan")))
    registry.get("phone_call").handler("+36301234567", "Per l'appuntamento.", "maria")
    assert client.placed[0]["persona"] == "maria" and "sono Maria," in client.placed[0]["greeting"]


def test_when_the_name_set_for_on_behalf_of_is_the_assistants_own_the_owner_of_the_contacts_is_named():
    client, registry = build(on_behalf_of="Shan", assistant=lambda slug: ("shan", "Shan"), contacts=Contacts({"name": "Andrea", "is_self": True}))
    registry.get("phone_call").handler("+36301234567", "Per il Natale.")
    assert "sono Shan," in client.placed[0]["greeting"] and "per conto di Andrea" in client.placed[0]["greeting"]


def test_a_call_with_no_personality_keeps_the_old_greeting_and_asks_for_none():
    client, registry = build(assistant=lambda slug: ("", ""))
    registry.get("phone_call").handler("+36301234567", "Per il Natale.")
    assert client.placed[0]["persona"] is None and "sono un assistente virtuale" in client.placed[0]["greeting"]


def test_the_default_personality_of_calls_names_itself_in_the_greeting():
    client, registry = build(assistant=lambda slug: ("@default", "Assistente"))
    registry.get("phone_call").handler("+36301234567", "Per il Natale.", "@default")
    assert client.placed[0]["persona"] == "@default" and "sono Assistente," in client.placed[0]["greeting"]


def test_lines_that_were_not_said_come_back_with_what_the_other_side_said():
    client, registry = build()
    registry.get("phone_call").handler("+36301234567", "Per il Natale.")
    client.heard = lambda call_id, after=-1, timeout_s=15.0: {"text": "vado a Milano", "status": "active", "index": 6, "unsaid": ["Dimmi del Natale"]}
    out = registry.get("phone_listen").handler("c1", 1.0)
    assert out["unsaid"] == ["Dimmi del Natale"] and out["text"] == "vado a Milano"


def test_a_line_says_up_to_which_words_of_the_other_side_it_was_written_for():
    client, registry = build()
    registry.get("phone_call").handler("+36301234567", "Per il Natale.")
    registry.get("phone_say").handler("c1", "Ciao")                                   # nothing read yet
    assert client.said[-1] == ("c1", "Ciao", False, -1)
    registry.get("phone_listen").handler("c1", 1.0)                                    # reads up to event 4
    registry.get("phone_say").handler("c1", "Milano, che bello")
    assert client.said[-1] == ("c1", "Milano, che bello", False, 4)


def test_the_opening_follows_the_persons_choice():
    g = call_api_client.build_greeting
    assert g("Andrea", "Per il Natale.", "Shan", "ai") == "Buongiorno, sono Shan, un assistente virtuale basato su intelligenza artificiale. Per il Natale."
    assert g("Andrea", "Per il Natale.", "", "ai") == "Buongiorno, sono un assistente virtuale basato su intelligenza artificiale. Per il Natale."
    assert g("Andrea", "Per il Natale.", "Shan", "name") == "Buongiorno, sono Shan. Per il Natale."
    assert g("Andrea", "Per il Natale.", "", "name") == "Buongiorno. Per il Natale."
    assert g("Andrea", "Per il Natale.", "Shan", "none") == "Buongiorno. Per il Natale."
    assert "per conto di Andrea" in g("Andrea", "Per il Natale.", "Shan", "ai_behalf")


def test_the_settings_of_the_person_decide_the_name_the_opening_and_for_whom_it_calls():
    chosen = {"intro": "ai_behalf", "ai_name": "Luna", "on_behalf_of": "Rossi Srl"}
    client, registry = Client(), ToolRegistry()
    telephony_tools.register_phone_tools(registry, client, None, "Andrea", assistant=lambda slug: ("shan", "Shan"), intro=lambda: chosen)
    registry.get("phone_call").handler("+36301234567", "Per un preventivo.")
    g = client.placed[0]
    assert "sono Luna," in g["greeting"] and "per conto di Rossi Srl" in g["greeting"] and g["disclose"] is True
    chosen.update(ai_name="", intro="name")                                   # no name set: the personality's; the opening says only that
    registry.get("phone_call").handler("+36301234567", "Per un preventivo.")
    g = client.placed[1]
    assert g["greeting"] == "Buongiorno, sono Shan. Per un preventivo." and g["disclose"] is False
    chosen.update(intro="none")
    registry.get("phone_call").handler("+36301234567", "Per un preventivo.")
    assert client.placed[2]["greeting"] == "Buongiorno. Per un preventivo." and client.placed[2]["disclose"] is False


def test_a_client_places_a_call_without_the_ai_statement_only_when_the_person_chose_so():
    c = call_api_client.CallAPICallClient.__new__(call_api_client.CallAPICallClient)
    try:
        c.place_call("+36301234567", "Buongiorno. Per un preventivo.")
        raise AssertionError("a greeting without the AI statement was accepted")
    except ValueError:
        pass
    c._call = lambda *a, **k: {"call_id": "c1", "status": "calling"}
    c.place_timeout = 5
    assert c.place_call("+36301234567", "Buongiorno. Per un preventivo.", disclose=False)["status"] == "calling"


class Book:
    """A stand-in for the Contacts: `find` and `match_phone` as the store has them."""
    def __init__(self, *contacts):
        self.items = contacts

    def self_contact(self):
        return None

    def match_phone(self, number):
        return None

    def find(self, query, limit=5):
        from tadamoo.contacts import _fold
        q = _fold(query)
        return [c for c in self.items if q in _fold(c["name"])]


def contact(name, phones=("+36304083580",), org="", emails=()):
    return {"name": name, "organization": org, "role": "", "relationship_notes": "", "sharing_notes": "",
            "phones": [{"number": n, "label": ""} for n in phones], "emails": [{"address": e, "label": ""} for e in emails]}


def with_book(*contacts):
    client, registry = Client(), ToolRegistry()
    telephony_tools.register_phone_tools(registry, client, None, "Andrea", contacts=Book(*contacts), assistant=lambda slug: ("shan", "Shan"))
    return client, registry


def test_a_call_to_a_name_takes_the_number_saved_for_that_contact():
    client, registry = with_book(contact("Sanyi"), contact("Martina", ("+36201112222",)))
    registry.get("phone_call").handler("sanyi", "Karácsony.")
    assert client.placed[0]["number"] == "+36304083580"


def test_a_name_that_is_unknown_ambiguous_or_has_two_numbers_is_asked_not_guessed():
    import pytest
    client, registry = with_book(contact("Martina Rossi"), contact("Martina Bianchi"), contact("Sanyi", ("+36304083580", "+36201112222")), contact("Luca", ()))
    call = registry.get("phone_call").handler
    for who, said in (("Nessuno", "No contact is called"), ("Martina", "More than one contact"), ("Sanyi", "more than one number"), ("Luca", "no phone number")):
        with pytest.raises(ValueError, match=said):
            call(who, "Per un favore.")
    assert client.placed == []
    call("+36301234567", "Per un favore.")                                      # a number is still a number
    assert client.placed[0]["number"] == "+36301234567"


def test_the_contact_lookup_gives_numbers_and_emails():
    _, registry = with_book(contact("Martina Rossi", ("+36201112222",), "Studio Rossi", ("martina@example.com",)))
    got = registry.get("contact_find").handler("martina")
    assert got["matches"][0]["emails"] == [{"label": "", "address": "martina@example.com"}]
    assert got["matches"][0]["phones"] == [{"label": "", "number": "+36201112222"}] and got["note"] == ""
    assert registry.get("contact_find").handler("nobody")["note"].startswith("No contact matches")


def test_the_language_asked_for_is_the_language_of_the_greeting_the_voice_and_the_reminder():
    client, registry = with_book(contact("Sanyi"))
    out = registry.get("phone_call").handler("Sanyi", "Mit csinálsz karácsonykor?", "", "Hungarian")
    g = client.placed[0]
    assert g["lang"] == "hu" and g["disclose"] is True
    assert g["greeting"] == "Jó napot kívánok, Shan vagyok, egy mesterséges intelligenciára épülő virtuális asszisztens, és Andrea nevében telefonálok. Mit csinálsz karácsonykor?."
    assert out["language"] == "hu" and "every line you say" in out["reminder"]
    registry.get("phone_call").handler("+36301234567", "Per il Natale.")      # no language: as before, in Italian and with the default voice language
    assert client.placed[1]["lang"] is None and client.placed[1]["greeting"].startswith("Buongiorno, sono Shan,")


def test_a_language_is_a_code_or_a_name_and_the_greeting_exists_in_each():
    from tadamoo.integrations.call_api_client import build_greeting, language_code, has_ai_disclosure
    import pytest
    assert [language_code(x) for x in ("hu", "Ungherese", "ENGLISH", "tedesco", "français", "es", "", "pl")] == ["hu", "hu", "en", "de", "fr", "es", "", "pl"]
    with pytest.raises(ValueError):
        language_code("klingon-like")
    for code in ("it", "en", "hu", "de", "fr", "es", "pl"):                    # a language without a frame opens in English
        g = build_greeting("Andrea", "Why.", "Shan", "ai_behalf", code)
        assert has_ai_disclosure(g), code
    assert build_greeting("Andrea", "Why.", "Shan", "ai_behalf", "pl").startswith("Hello, I am Shan,")
    assert build_greeting("Andrea", "Perche'.", "", "ai_behalf", "it") == "Buongiorno, sono un assistente virtuale basato su intelligenza artificiale e chiamo per conto di Andrea. Perche'."
