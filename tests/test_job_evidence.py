"""The values of an answer that no result holds (tadamoo/job/evidence.py), and what the final check does with them."""
from types import SimpleNamespace

from tadamoo.job import evidence


def call(name, output, error=False, **arguments):
    return SimpleNamespace(tool_name=name, arguments=arguments, output=output, is_error=error)


WEB = call("web_search", "Bus Milano - Courmayeur: departs 03:05, 19.50 EUR")


def test_a_time_no_page_said_is_found_and_one_it_said_is_not():
    assert evidence.unsupported("Partenza 03:05, arrivo ~06:16", [WEB]) == ["06:16"]
    assert evidence.unsupported("Partenza 3.05", [WEB]) == []


def test_a_value_said_openly_to_be_unverified_is_left_alone():
    assert evidence.unsupported("Arrivo 06:16 (non verificato)", [WEB]) == []
    assert evidence.unsupported("It arrives at about 06:16", [WEB]) == []


def test_the_agents_own_file_read_again_is_no_source():
    calls = [WEB, call("write_file", "ok", path="r.md", content="bus alle 09:35"), call("read_file", "bus alle 09:35", path="r.md")]
    assert evidence.unsupported("Fatto.", calls) == ["09:35"]
    assert evidence.unsupported("Fatto.", calls + [call("web_fetch", "09:35 Aosta", url="https://x.it")]) == []
    assert evidence.unsupported("Fatto.", calls, since=2) == []                    # a file of an earlier request is not judged again


def test_work_without_research_and_the_persons_own_values_are_not_looked_at():
    assert evidence.unsupported("Il test parte alle 09:35", [call("shell_command", "ok", command="pytest")]) == []
    assert evidence.unsupported("Riunione alle 09:35", [WEB], said="fissala alle 9:35") == []


def test_addresses_and_phones():
    calls = [call("web_fetch", "Hotel Rossi tel. +39 0165 884 111", url="https://www.hotelrossi.it/camere")]
    assert evidence.unsupported("https://hotelrossi.it/camere +39 0165884111", calls) == []
    assert evidence.unsupported("https://hotelrossi.it/prenota", calls) == ["https://hotelrossi.it/prenota"]


def test_prices_ratios_and_versions_are_not_times():
    assert evidence.unsupported("Costa 19.50 euro, versione 3.12, 50.25%", [WEB]) == []


def test_the_finding_names_the_values_and_what_to_do():
    said = evidence.finding(["06:16"])
    assert "06:16" in said and "not verified" in said and evidence.finding([]) == ""
