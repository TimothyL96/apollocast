"""Decision provenance diagnostics never alter protected eligibility."""

import os
import unittest
from unittest import mock

from run_engine import process, selection
from tests import test_managed_collective as fixture


class DecisionProvenanceTests(unittest.TestCase):
    def test_opt_in_source_groups_and_sensitivity_keep_legacy_outcome(self):
        a, b = "1" * 64, "2" * 64
        tree_a, tree_b = "a" * 40, "b" * 40
        comparison = dict(candidates=[dict(run=a, candidate=dict(target=tree_a)),
                                      dict(run=b, candidate=dict(target=tree_b))], eligible_runs=[a, b])
        def ballot(voter, source, ranking):
            return dict(voter=voter, source=source * 64, ranking=ranking, veto=[])
        policy = dict(method="preference", ballots=[ballot("judge-a", "3", [a]),
                      ballot("judge-copy", "3", [a]), ballot("judge-b", "4", [b])])
        legacy = selection.tally(comparison, policy)
        result = selection.tally(comparison, dict(policy, diagnostics=True))
        self.assertNotIn("diagnostics", legacy)
        for key in ("selected_tree", "selected_runs", "reason", "scores", "ballots", "vetoed_trees"):
            self.assertEqual(result[key], legacy[key])
        diagnostics = result["diagnostics"]
        self.assertEqual([group["submissions"] for group in diagnostics["source_groups"]], [2, 1])
        self.assertEqual(diagnostics["blinded_assessment"], "not-performed")
        self.assertIn("independence-unknown", diagnostics["source_reuse"])
        self.assertFalse(diagnostics["reversed_ballot_order_changes_selection"])
        self.assertEqual([entry["selected_tree"] for entry in diagnostics["leave_one_source_out"]], [tree_b, tree_a])
        self.assertIsNone(result["selected_tree"])
        with self.assertRaises(ValueError):
            selection.tally(comparison, dict(policy, diagnostics=1))

    def test_removing_required_source_still_reports_missing_voter(self):
        a = "1" * 64
        comparison = dict(candidates=[dict(run=a, candidate=dict(target="a" * 40))], eligible_runs=[a])
        policy = dict(method="majority", ballots=[dict(voter="required", source="2" * 64, ranking=[a], veto=[])],
                      required_voters=["required"], diagnostics=True)
        result = selection.tally(comparison, policy)
        self.assertEqual(result["diagnostics"]["leave_one_source_out"][0]["reason"], "missing-required-voters")
        self.assertIsNone(result["diagnostics"]["leave_one_source_out"][0]["selected_tree"])


@unittest.skipUnless(os.name == "posix" and process.available(), "trusted POSIX lifecycle")
class ReviewedReportDiagnosticsTests(unittest.TestCase):
    setUp = fixture.ReportBallotTests.setUp
    git = fixture.ReportBallotTests.git
    candidate = fixture.ReportBallotTests.candidate

    def test_reviewed_reports_retain_legacy_protection_and_expose_diagnostics(self):
        original = selection.tally
        seen = []
        active = False
        def with_diagnostics(comparison, request):
            nonlocal active
            if not active and request.get("ballots") and "diagnostics" not in request:
                active = True
                try:
                    result = original(comparison, dict(request, diagnostics=True))
                finally:
                    active = False
                seen.append(result["diagnostics"])
                return result
            return original(comparison, request)
        actual_preview = selection.preview
        published = []
        def collect_preview(*args, **kwargs):
            result = actual_preview(*args, **kwargs)
            if "report_sources" in result["outcome"]:
                published.append(result["outcome"])
            return result
        with mock.patch.object(selection, "tally", side_effect=with_diagnostics), \
                mock.patch.object(selection, "preview", side_effect=collect_preview):
            fixture.ReportBallotTests.test_acquire_reviewed_ballots_deduplicate_and_revalidate(self)
        self.assertTrue(published)
        self.assertTrue(all(item["request"]["diagnostics"] for item in published))
        self.assertTrue(all("effective-preference-fingerprint" in item["diagnostics"]["source_reuse"] for item in published))
        self.assertTrue(seen)
        self.assertTrue(any(any(group["submissions"] == 2 for group in item["source_groups"]) for item in seen))
        self.assertTrue(all(item["blinded_assessment"] == "not-performed" for item in seen))
