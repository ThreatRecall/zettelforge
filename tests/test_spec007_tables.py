# ruff: noqa: S101
"""Explicit technique mappings are suggestions with a row-sized evidence span."""

import pytest

from zettelforge import extract_relationships


def test_table_procedures_have_local_direction_and_character_spans():
    rows = [
        "| Execution | T1059 | Command and Scripting Interpreter | APT81 uses a scripting host. |",
        "T1083\tFile and Directory Discovery\tSkyQuill can list the working directory.",
        "T1059.001  PowerShell  APT81 has used the interpreter.",
    ]
    text = "Résumé.\r\n" + "\r\n".join(rows) + "\r\n"
    edges = extract_relationships(text)
    assert [(r.from_value, r.relationship, r.to_type, r.to_value, r.method) for r in edges] == [
        ("apt81", "USES", "attack_pattern", "t1059", "technique_procedure"),
        ("skyquill", "USES", "attack_pattern", "t1083", "technique_capability"),
        ("apt81", "USES", "attack_pattern", "t1059.001", "technique_procedure"),
    ]
    assert [text[r.start : r.end] for r in edges] == rows


@pytest.mark.parametrize(
    "row",
    [
        "T1059  Example  APT81 might execute a script.",
        "T1059  Example  APT81 does not execute a script.",
        "T1059  Example  APT81 can never execute a script.",
        "T1059  Example  APT81 and APT82 use a scripting host.",
        "T1059  Example  APT81 uses a scripting host?",
        "T1059  Mitigation  APT81 executes a script.",
        "T1059  Example  They execute a script.",
        "T1059.0001  Example  APT81 executes a script.",
        "T1059  T1059.001  APT81 executes a script.",
        "T1059  APT81 executes a script.",
        "T1059  Example  APT81.",
        "T1059  Example  APT81 can run.",
        "T1059  Example  APT81 executes a script. The mapping was disputed.",
        "T1059  Example  APT81 mentions a scripting host.",
        "APT81. \nT1059  Example  The group executes a script.",
    ],
)
def test_table_requires_a_single_id_and_an_affirmative_local_subject(row):
    assert not extract_relationships(row)
