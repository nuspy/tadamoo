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
