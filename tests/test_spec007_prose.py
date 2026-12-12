# ruff: noqa: S101
"""A report's original characters remain the only evidence for a suggestion."""

import pytest

from zettelforge import extract_relationships


@pytest.mark.parametrize(
    ("line", "subject", "target"),
    [
        (
            "**APT81** used [Cobalt Strike](https://example.org/notice) in June",
            "apt81",
            "cobalt-strike",
        ),
        ("Analysis of APT81's use of Cobalt Strike", "apt81", "cobalt-strike"),
        ("### Background\nThe group named Frost Finch used SilverKey", "frost-finch", "silverkey"),
        ("Ambervale used BrightPine to collect data", "ambervale", "brightpine"),
        ("A vendor explained how APT81 used Cobalt Strike last year", "apt81", "cobalt-strike"),
        (
            "Variants of EmberMoth use the Stone137 hashing algorithm for verification",
            "embermoth",
            "stone137",
        ),
        ("The report explains how APT81 deployed RedPine to collect data", "apt81", "redpine"),
        ("APT28 was observed to use Cobalt Strike", "apt28", "cobalt-strike"),
        ("Researchers observed APT28 use Cobalt Strike", "apt28", "cobalt-strike"),
    ],
)
def test_report_frame_and_evidence(line, subject, target):
    source = "Résumé.  " + line + ". Subsequent paragraph."
    (suggestion,) = extract_relationships(source)
    assert (suggestion.from_value, suggestion.relationship, suggestion.to_value) == (
        subject,
        "USES",
        target,
    )
    assert source[suggestion.start : suggestion.end] == line


@pytest.mark.parametrize(
    "line",
    [
        "### Rejected\nAPT81 used SilverKey.",
        "A vendor denied that APT81 used Cobalt Strike.",
        "The authors disputed APT81's use of SilverKey.",
        "**APT81** did [not](https://example.org/notice) use SilverKey.",
        "~~APT81 used SilverKey~~.",
        "An analysis of APT81 and APT82's use of Cobalt Strike.",
        "Ambervale and GoldWren used BrightPine to collect data.",
        "Two versions of AmberMoth and AmberPine use BlueFile.",
        "An investigation of APT81 using Mimikatz.",
        "The report ruled out that APT28 used Cobalt Strike.",
        "There is insufficient evidence that APT28 used Cobalt Strike.",
        "The team questioned whether APT28 used Cobalt Strike.",
        "The team challenged the conclusion that APT28 used Cobalt Strike.",
    ],
)
def test_formatted_negation_and_ambiguous_attribution(line):
    assert not extract_relationships(line)


@pytest.mark.parametrize("mark", ["```", "~~~~"])
def test_fences_neither_join_clauses_nor_shift_offsets(mark):
    example = (
        f"{mark}txt\r\nAPT28 deployed Cobalt Strike.\r\nAPT29 deployed Mimikatz.\r\n"
        "T1083  File Discovery  SkyQuill can list a folder.\r\n"
        "APT81:\r\n- Invoked Mimikatz.\r\n"
    )
    assert not extract_relationships(example)
    text = "Résumé.\r\n" + example + mark + "\r\nAPT81 deployed RedPine."
    (suggestion,) = extract_relationships(text)
    assert text[suggestion.start : suggestion.end] == "APT81 deployed RedPine"
