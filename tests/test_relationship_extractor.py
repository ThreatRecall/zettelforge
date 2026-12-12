# ruff: noqa: S101
"""Synthetic statements only. The scorer and its labels are intentionally separate."""

import pytest

from zettelforge.relationship_extractor import RelationshipCandidate, extract_relationships


@pytest.mark.parametrize(
    ("sentence", "expected"),
    [
        ("In 2024, APT-81 used Cobalt Strike for testing purposes", None),
        (
            "In 2024, APT-81 used Cobalt Strike for delivery",
            ("intrusion_set", "apt-81", "USES", "tool", "cobalt-strike"),
        ),
        (
            "The threat group Blue Finch deployed RedPine to collect data",
            ("actor", "blue-finch", "USES", "tool", "redpine"),
        ),
        (
            "The actor known as Blue Finch was observed using SeedLake",
            ("actor", "blue-finch", "USES", "tool", "seedlake"),
        ),
        (
            "Researchers have confirmed that APT81 has used T1059.001 in Europe",
            ("intrusion_set", "apt81", "USES", "attack_pattern", "t1059.001"),
        ),
        (
            "We observed Fancy Bear using the backdoor called Pine Hill",
            ("intrusion_set", "fancy-bear", "USES", "tool", "pine-hill"),
        ),
        (
            "BlueWasp ransomware is known to use PowerShell",
            ("tool", "bluewasp", "USES", "attack_pattern", "powershell"),
        ),
        (
            "APT81 is using a tool known as Coffee Pine",
            ("intrusion_set", "apt81", "USES", "tool", "coffee-pine"),
        ),
        (
            "Cobalt Strike was used by APT81 in March",
            ("intrusion_set", "apt81", "USES", "tool", "cobalt-strike"),
        ),
        (
            "CVE-2024-0001 is being actively exploited by APT81",
            ("intrusion_set", "apt81", "EXPLOITS", "cve", "cve-2024-0001"),
        ),
        (
            "The Green Isle campaign exploited the vulnerability CVE-2024-0001",
            ("campaign", "green-isle", "EXPLOITS", "cve", "cve-2024-0001"),
        ),
        (
            "APT81 has been exploiting CVE-2024-0001, a known issue",
            ("intrusion_set", "apt81", "EXPLOITS", "cve", "cve-2024-0001"),
        ),
        ("In July 2022, APT81 specifically targeted a city", None),
        (
            "APT81 targets the energy sector in Poland",
            ("intrusion_set", "apt81", "TARGETS", "target", "energy-sector"),
        ),
        (
            "APT81 has targeted New York since 2024",
            ("intrusion_set", "apt81", "TARGETS", "location", "new-york"),
        ),
        (
            "The Cedar Bank was targeted by the River Isle gang",
            ("actor", "river-isle", "TARGETS", "organization", "cedar-bank"),
        ),
        (
            "The Blue Finch gang is targeting Windows devices",
            ("actor", "blue-finch", "TARGETS", "asset", "windows-devices"),
        ),
        ("APT81 targeted Microsoft", ("intrusion_set", "apt81", "TARGETS", "target", "microsoft")),
        (
            "The campaign dubbed Blue Finch has been attributed to APT81",
            ("campaign", "blue-finch", "ATTRIBUTED_TO", "intrusion_set", "apt81"),
        ),
        (
            "The Green Isle backdoor was attributed to the River Isle group",
            ("tool", "green-isle", "ATTRIBUTED_TO", "actor", "river-isle"),
        ),
    ],
)
def test_direction_and_sentence_evidence(sentence, expected):
    prefix = "📌 Dépêche.\n\n\t"
    text = prefix + sentence + ".  Other information."
    if expected is None:
        assert extract_relationships(text) == []
    else:
        assert extract_relationships(text) == [
            RelationshipCandidate(*expected, len(prefix), len(prefix + sentence))
        ]


@pytest.mark.parametrize(
    "text",
    [
        "",
        "APT28 and APT29 used Cobalt Strike.",
        "APT28 did not use Cobalt Strike.",
        "APT28 might have used Cobalt Strike.",
        "Possibly APT28 used Cobalt Strike.",
        "Unconfirmed examples, e.g. APT28 used Cobalt Strike.",
        "A disputed claim, i.e. APT28 targeted Paris.",
        "Hypothetical example, E. G. APT28 used Cobalt Strike.",
        "Unverified examples, e.g.\n\nAPT28 used Cobalt Strike.",
        "Examples only, cf. APT28 targeted Paris.",
        "APT28 uses Cobalt Strike?",
        "The claim that APT28 uses Cobalt Strike was disputed.",
        "Cobalt Strike uses APT28.",
        "APT28 mentions Cobalt Strike.",
        "APT28 uses the net.",
        "APT28 targeted a city.",
        "APT28 uses Cobalt Strike or another tool.",
        "APT28 and Cobalt Strike were mentioned together.",
        "APT28 uses Cobalt Strike for delivery, allegedly.",
        "APT28 was not observed using CS Beacon.",
        "It used CS Beacon.",
        "APT28 was used to deploy Mimikatz.",
        "APT28 is used by Cobalt Strike.",
        "The tool APT28 exploits CVE-2024-1111.",
        "CVE-2024-0001 exploits APT28.",
        "APT28 exploited Windows.",
        "Cobalt Strike uses Cobalt Strike.",
        "APT28 was attributed to APT29.",
        "The campaign was attributed to APT28.",
        "A comparison of APT28 using Mimikatz.",
        "Cobalt Strike was used by APT28 and APT29.",
        "Cobalt Strike was used by APT28, APT29.",
        "Cobalt Strike was used by APT28 & APT29.",
        "APT28 used Cobalt Strike and an unspecified tool.",
        "APT28 used Cobalt Strike, Mimikatz.",
        "It targeted Paris, allegedly.",
        "APT28 was known using Cobalt Strike.",
        "APT28 used to target Paris.",
        "APT28 and APT29 had targeted Paris and used Cobalt Strike.",
        "APT28 used a CVE exploited by APT29.",
        "APT28 used a tool called Another Item, a claim since denied.",
    ],
)
def test_abstains_on_negation_uncertainty_bad_direction_and_composites(text):
    assert not extract_relationships(text)


def test_preserves_first_quote_and_discards_duplicate_surface():
    text = "   APT28  was\n using  Cobalt Strike for research. APT28 used Cobalt Strike. APT28 targeted Paris."
    first, second = extract_relationships(text)
    assert text[first.start : first.end] == "APT28  was\n using  Cobalt Strike for research"
    assert text[second.start : second.end] == "APT28 targeted Paris"


def test_bounded_work_and_no_partial_claim_at_cutoff():
    sentence = "APT28 used Cobalt Strike"
    assert not extract_relationships(
        "x. " * ((65536 - len(sentence)) // 3) + sentence + " or Mimikatz."
    )
    assert not extract_relationships(sentence + " for " + "x" * 1024)
    claims = extract_relationships(" ".join(f"APT{i} used Mimikatz." for i in range(200)))
    assert len(claims) == 32
    assert [c.from_value for c in claims] == [f"apt{i}" for i in range(32)]


@pytest.mark.parametrize(
    ("statement", "expected"),
    [
        (
            "AmberMoth is a remote access tool that has been used by APT81 since May 2024",
            ("intrusion_set", "apt81", "USES", "tool", "ambermoth"),
        ),
        (
            "AmberMoth, a backdoor, targets Paris",
            ("tool", "ambermoth", "TARGETS", "location", "paris"),
        ),
        (
            "RedMint is a lightweight tool used by Pine Light",
            ("entity", "pine-light", "USES", "tool", "redmint"),
        ),
        (
            "Blue Raven is a campaign that has targeted users in Canada",
            ("campaign", "blue-raven", "TARGETS", "location", "canada"),
        ),
        ("BlueMoth uses Mimikatz", ("entity", "bluemoth", "USES", "tool", "mimikatz")),
        (
            "APT28 (Fancy Bear) used Cobalt Strike for support",
            ("intrusion_set", "apt28", "USES", "tool", "cobalt-strike"),
        ),
        (
            "APT81 uses lights.exe in this case",
            ("intrusion_set", "apt81", "USES", "tool", "lights.exe"),
        ),
    ],
)
def test_role_in_definition_apposition_and_alias(statement, expected):
    assert extract_relationships(statement) == [RelationshipCandidate(*expected, 0, len(statement))]


@pytest.mark.parametrize(
    ("statement", "kind", "labels"),
    [
        (
            "APT81 used Cobalt Strike and Mimikatz for research",
            "USES",
            ["cobalt-strike", "mimikatz"],
        ),
        (
            "APT81 targeted institutions in Canada, Spain, and France",
            "TARGETS",
            ["canada", "spain", "france"],
        ),
        ("APT81 was observed targeting London and Tokyo", "TARGETS", ["london", "tokyo"]),
        (
            "APT81 exploited CVE-2024-2222 and CVE-2024-3333",
            "EXPLOITS",
            ["cve-2024-2222", "cve-2024-3333"],
        ),
    ],
)
def test_coordinated_objects_require_single_agent(statement, kind, labels):
    edges = extract_relationships(statement)
    assert [(e.from_value, e.relationship, e.to_value) for e in edges] == [
        ("apt81", kind, label) for label in labels
    ]
    assert all(statement[e.start : e.end] == statement for e in edges)


@pytest.mark.parametrize(
    "text",
    [
        "APT28 (APT29) used Cobalt Strike.",
        "The campaign with BlueMoth used Mimikatz.",
        "BlueMoth is Android malware written in Python.",
        "BlueMoth was reportedly used by APT81.",
        "AmberMoth is a backdoor used by researchers.",
        "AmberMoth is a backdoor used by Several Groups.",
        "AmberMoth is a backdoor used by APT81 and APT82.",
        "AmberMoth is a backdoor used by APT81, APT82.",
        "AmberMoth is a backdoor used by APT81 or APT82.",
        "AmberMoth and RedMint are backdoors used by APT81.",
        "APT81 targets They.",
        "APT81 targeted users in France and another country.",
        "APT81 targets users in France or Germany.",
        "APT81 is a backdoor used by APT82.",
        "APT81 used Cobalt Strike, APT82 used Mimikatz.",
        "APT81 exploited "
        + ", ".join([f"CVE-2024-{i:04}" for i in range(12)])
        + ", and CVE-2024-1234.",
    ],
)
def test_ambiguous_names_lists_and_platform_descriptions(text):
    assert not extract_relationships(text)


@pytest.mark.parametrize(
    ("statement", "subject", "actions"),
    [
        (
            "After reviewing the report, analysts confirmed that APT81 deployed AmberMist for delivery",
            "apt81",
            [("USES", "ambermist")],
        ),
        (
            "According to a recent report, APT81 used open-source tools such as Mimikatz and Cobalt Strike",
            "apt81",
            [("USES", "mimikatz"), ("USES", "cobalt-strike")],
        ),
        (
            "The report: APT81 exploited a critical vulnerability in MyApp (CVE-2024-9999)",
            "apt81",
            [("EXPLOITS", "cve-2024-9999")],
        ),
        (
            "APT81 exploited the critical vulnerability tracked as CVE-2024-1111 to gain access",
            "apt81",
            [("EXPLOITS", "cve-2024-1111")],
        ),
        (
            "In March 2023, Green Labs identified BlueMoth targeting Paris using a new approach",
            "bluemoth",
            [("TARGETS", "paris")],
        ),
        ("Researchers observed APT28 use Mimikatz", "apt28", [("USES", "mimikatz")]),
        (
            "APT28 had targeted Paris and used Cobalt Strike",
            "apt28",
            [("TARGETS", "paris"), ("USES", "cobalt-strike")],
        ),
        (
            "The threat actor APT28 (active since 2016) leveraged a custom tool named AmberSky",
            "apt28",
            [("USES", "ambersky")],
        ),
        (
            "BlueMoth was also observed leveraging a new tunneler named AmberSky",
            "bluemoth",
            [("USES", "ambersky")],
        ),
    ],
)
def test_reports_keep_authoritative_quote_and_direct_subject(statement, subject, actions):
    text = "Note. " + statement + "."
    assert [
        (t.from_value, t.relationship, t.to_value, text[t.start : t.end])
        for t in extract_relationships(text)
    ] == [(subject, rel, obj, statement) for rel, obj in actions]


@pytest.mark.parametrize(
    "statement",
    [
        "After reviewing the report, analysts denied that APT81 deployed AmberMist.",
        "According to the note, APT81 and APT82 used Cobalt Strike.",
        "The false report: APT81 exploited a vulnerability in MyApp (CVE-2024-9999).",
        "The report: APT81 exploited a vulnerability in MyApp (CVE-2024-9999) or a different bug.",
        "The threat actor APT28 (active with APT29) leveraged a custom tool named AmberSky.",
        "Researchers observed APT81 and APT82 targeting Paris.",
        "The report: APT81 used a tool later identified as unrelated, a claim since disputed.",
    ],
)
def test_report_context_cannot_remove_qualifications(statement):
    assert not extract_relationships(statement)
