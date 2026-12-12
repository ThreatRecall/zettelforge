# ruff: noqa: S101
import pytest

from zettelforge._report_clauses import action_lists, procedure
from zettelforge.relationship_extractor import extract_relationships


@pytest.mark.parametrize(
    ("text", "predicate", "name"),
    [
        ("APT81 invoked colorcheck.exe before reporting status", "USES", "colorcheck.exe"),
        ("APT81 ran Mimikatz in January", "USES", "mimikatz"),
        ("BlueMoth malware launches the utility AmberFox", "USES", "amberfox"),
        (
            "PineBolt establishes communication with the Sandy Lake messaging service",
            "USES",
            "sandy-lake",
        ),
        ("PineBolt stored a snapshot via the Ice Bay storage service", "USES", "ice-bay"),
        ("PineBolt connected to LakeStorage", "USES", "lakestorage"),
        ("PineBolt communicated through a Coral Sun bot", "USES", "coral-sun"),
        ("APT81 took advantage of CVE-2024-1234", "EXPLOITS", "cve-2024-1234"),
        (
            "PineBolt gained access by exploiting a flaw in Acme (CVE-2024-1234)",
            "EXPLOITS",
            "cve-2024-1234",
        ),
        ("BlueMoth targets devices running Windows 11", "TARGETS", "windows-11"),
        ("BlueMoth attacks iOS devices", "TARGETS", "ios"),
    ],
)
def test_active(text, predicate, name):
    doc = "Préface. \n " + text + "."
    [candidate] = extract_relationships(doc)
    assert doc[candidate.start : candidate.end] == text
    assert candidate.method == "directed_text"
    assert (candidate.relationship, candidate.to_value) == (predicate, name)


@pytest.mark.parametrize(
    "statement",
    [
        "APT81 launches Cobalt Strike or Mimikatz",
        "APT81 and APT82 invoked Mimikatz",
        "APT81 invoked BluePine and Mimikatz",
        "APT81 did not invoke Mimikatz",
        "APT81 reportedly launched Mimikatz",
        "APT81 might have launched Mimikatz",
        "A comparison of APT81 launching Mimikatz",
        "APT81 communicates with its C2 server",
        "BlueMoth established contact with the C2 service",
        "BlueMoth sends updates via C&C",
        "BlueMoth sends data via an unknown service",
        "BlueMoth connected to Proxy",
        "BlueMoth used TrickBee and RainFox",
        "BlueMoth was called PineSun",
        "The app called PineSun",
        "BlueMoth called RainFox",
        "BlueMoth targeted devices running Windows and Linux",
        "BlueMoth accessed a site mentioning CVE-2024-1111",
        "BlueMoth took advantage of multiple vulnerabilities CVE-2024-1111, CVE-2024-1122",
        "BlueMoth contacted APT81",
        "BlueMoth launches BlueMoth",
    ],
)
def test_ambiguous_and_unconfirmed(statement):
    assert procedure(statement, 0, len(statement)) is None


def test_list_scope_and_quote():
    text = "Preamble.\n## APT81:\n- Invoked Mimikatz.\n- Took advantage of CVE-2024-1234.\n- Could contact LakeStorage.\n- Ran aTool."
    a, b = action_lists(text)
    assert (a.from_value, b.from_value) == ("apt81", "apt81")
    assert text[a.start : a.end] == "## APT81:\n- Invoked Mimikatz."
    assert text[b.start : b.end].endswith("CVE-2024-1234.")


def test_unnamed_heading_and_suspended_actions():
    assert not list(action_lists("They:\n- Invoked Mimikatz."))
    assert not list(action_lists("APT81:\n\n- Invoked Mimikatz."))
    assert not list(action_lists("APT81:\n- Invoked Mimikatz. Possibly."))
    assert not list(action_lists("APT81 and APT82:\n- Invoked Mimikatz."))
    assert not list(extract_relationships("APT81 invoked Mimikatz for " + "i" * 1024))
    assert not list(extract_relationships("x" * 65536 + ". APT81 invoked Mimikatz."))


@pytest.mark.parametrize("aux", ["can use", "uses"])
def test_technique_statement_needs_its_own_evidence(aux):
    text = f"| T1001 | Title | APT81 {aux} AmberFox malware. |"
    candidates = extract_relationships(text)
    assert candidates[0].to_value == "t1001"
    if aux == "can use":
        assert len(candidates) == 1
    else:
        assert len(candidates) == 2
        assert candidates[1].to_value == "amberfox"
        assert text[candidates[1].start : candidates[1].end] == text
