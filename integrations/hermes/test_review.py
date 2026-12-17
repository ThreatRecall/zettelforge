"""Synthetic case and protocol checks for the optional Hermes command."""

from __future__ import annotations

import io
import json
import sys
import unittest
from datetime import UTC, datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any
from unittest.mock import Mock, patch

from zettelforge import Decision, DecisionMemory, Fact, SourceStatus

from . import register


class ReviewTests(unittest.TestCase):
    def setUp(self) -> None:
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()
        self.settings: dict[str, Any] = {
            "python": sys.executable,
            "root": str(self.root),
            "tenant_id": "training",
            "domain": "ops",
            "max_tlp": "GREEN",
            "source_ids": ["policy"],
        }
        self.ctx = Mock(spec=["get_config", "register_command"])
        self.ctx.get_config.side_effect = self.settings.get
        register(self.ctx)
        self.ctx.register_command.assert_called_once()
        self.assertEqual(self.ctx.register_command.call_args.args, ("zfreview",))
        self.handle = self.ctx.register_command.call_args.kwargs["handler"]

    def seed(self) -> tuple[DecisionMemory, SourceStatus]:
        start = datetime.now(UTC) - timedelta(hours=4)
        now = start
        db = DecisionMemory(self.root, tenant_id="training", clock=lambda: now)
        source = SourceStatus(
            domain="ops",
            source_id="policy",
            owner="Team",
            tlp="GREEN",
            reconciled_at=now,
            refresh_seconds=86400,
        )
        db.reconcile(source)
        text = "Sample exception is valid."
        fact = Fact(
            fact_id="exception",
            revision_id="original",
            domain="ops",
            tlp="GREEN",
            source_id="policy",
            reviewer="Example",
            valid_from=start,
            valid_until=start + timedelta(days=2),
            subject_type="service",
            subject="A",
            predicate="HAS_EXCEPTION",
            object_type="exception",
            object_value="1",
            quote_start=0,
            quote_end=len(text),
        )
        db.record_fact(fact, source_text=text)
        now = start + timedelta(hours=2)
        db.record_decision(
            Decision(
                case_id="case-42",
                revision_id="verdict-1",
                domain="ops",
                tlp="GREEN",
                disposition="closed",
                analyst="Example",
                decided_at=now,
                rationale="Training rationale",
                policy_revision="v1",
                evidence=("original",),
            )
        )
        now = start + timedelta(hours=3)
        db.record_fact(
            fact.model_copy(
                update={
                    "revision_id": "amended",
                    "prior_revision_id": "original",
                    "valid_until": start + timedelta(hours=1),
                }
            ),
            source_text="Sample exception had expired.",
        )
        return db, source.model_copy(update={"reconciled_at": now, "blocked": True})

    def test_replay_correction_and_live_revocation(self) -> None:
        db, block = self.seed()
        journal = self.root / "decisions.sqlite3"
        before = journal.read_bytes()
        response = json.loads(self.handle("case-42", platform="cli"))
        self.assertEqual(
            response,
            {
                "decision_revision": "verdict-1",
                "disposition": "closed",
                "pinned": ["original"],
                "applicable_at_decision": [],
                "needs_review": True,
                "reasons": ["corrected", "inactive"],
            },
        )
        self.assertEqual(journal.read_bytes(), before)
        self.assertEqual(list(self.root.iterdir()), [journal])
        missing = self.handle("missing", platform="cli")
        self.assertIn("No case", missing)
        self.settings["source_ids"] = []
        self.assertEqual(self.handle("case-42", platform="cli"), missing)
        self.settings["source_ids"] = ["policy"]
        db.reconcile(block)
        self.assertEqual(self.handle("case-42", platform="cli"), missing)

    def test_missing_store_never_created(self) -> None:
        self.assertIn("unavailable", self.handle("case-42", platform="cli"))
        self.assertFalse(list(self.root.iterdir()))

    @patch("subprocess.Popen")
    def test_deny_before_launch(self, launch: Mock) -> None:
        self.seed()
        for platform in ("", "discord", "telegram", "local", "desktop"):
            self.assertIn("local", self.handle("case-42", platform=platform))
        for value in ("", "../dir", "--tenant-id", "case-42\n", "case-42 ops", "a" * 257):
            self.assertIn("Usage", self.handle(value, platform="cli"))
        for key, value in (
            ("python", "python"),
            ("root", "."),
            ("domain", ""),
            ("tenant_id", " north"),
            ("max_tlp", "unrecognized"),
            ("source_ids", None),
            ("source_ids", "policy"),
            ("source_ids", [1]),
            ("source_ids", [""]),
        ):
            with patch.dict(self.settings, {key: value}):
                self.assertIn("unavailable", self.handle("case-42", platform="cli"))
        launch.assert_not_called()

    @patch("subprocess.Popen")
    def test_unverified_server_never_receives_id(self, launch: Mock) -> None:
        self.seed()
        partial = {
            "tools": [
                {"name": "zettelforge_decision_" + name}
                for name in ("replay", "history", "traverse", "precedents")
            ],
            "nextCursor": "more",
        }
        general = {"tools": [{"name": "zettelforge_remember"}]}
        for version, tools in (("2.12.0", general), ("2.13.1", general), ("2.13.1", partial)):
            process = launch.return_value.__enter__.return_value
            hello = {
                "protocolVersion": "2024-11-05",
                "serverInfo": {
                    "name": "zettelforge",
                    "version": version,
                },
            }
            process.stdout = io.BytesIO(
                b"".join(
                    json.dumps({"jsonrpc": "2.0", "id": index, "result": data}).encode() + b"\n"
                    for index, data in enumerate((hello, tools), 1)
                )
            )
            process.stdin = Mock()
            self.assertIn("unavailable", self.handle("case-42", platform="cli"))
            self.assertNotIn("case-42", str(process.stdin.write.call_args_list))
            self.assertEqual(process.stdin.write.call_count, 1 if version == "2.12.0" else 3)
