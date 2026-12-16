"""Deterministic execution acceptance checks for observed claim intervals."""

import itertools
import unittest

from run_engine import bottlenecks


class ObservedOccupancyAcceptance(unittest.TestCase):
    def test_interval_accounting_matches_independent_time_grid(self):
        # Enumerate simultaneous starts, touching boundaries, idle gaps and overlaps.
        windows = [(a, b) for a in range(4) for b in range(a + 1, 5)]
        def timestamp(second):
            return "2026-01-01T00:00:%02d+00:00" % second
        for intervals in itertools.product(windows, repeat=3):
            attempts = {str(i): dict(claimed_at=timestamp(a), ended_at=timestamp(b))
                        for i, (a, b) in enumerate(intervals)}
            timeline = [sum(a <= second < b for a, b in intervals) for second in range(4)]
            for slots in (1, 2, 3):
                with self.subTest(intervals=intervals, slots=slots):
                    actual = bottlenecks.occupancy(attempts, slots, True)
                    if max(timeline) > slots:
                        self.assertEqual(actual["coverage"], "partial")
                        self.assertIsNone(actual["busy_ms"])
                        self.assertIsNone(actual["overlap_ms"])
                        self.assertIsNone(actual["at_capacity_ms"])
                    else:
                        self.assertEqual(actual["coverage"], "complete")
                        self.assertEqual(actual["busy_ms"], 1000 * sum(n > 0 for n in timeline))
                        self.assertEqual(actual["overlap_ms"], 1000 * sum(n > 1 for n in timeline))
                        self.assertEqual(actual["at_capacity_ms"], 1000 * sum(n == slots for n in timeline))

    def test_incomplete_or_regressing_claim_times_never_report_measured_totals(self):
        cases = [
            dict(claimed_at="2026-01-01T00:00:00+00:00", ended_at=None),
            dict(claimed_at="2026-01-01T00:00:02+00:00", ended_at="2026-01-01T00:00:01+00:00"),
        ]
        for attempt in cases:
            with self.subTest(attempt=attempt):
                actual = bottlenecks.occupancy({"one": attempt}, 2, True)
                self.assertEqual(actual["coverage"], "partial")
                self.assertEqual(actual["unknown_intervals"], 1)
                self.assertIsNone(actual["busy_ms"])
                self.assertIsNone(actual["overlap_ms"])
                self.assertIsNone(actual["at_capacity_ms"])


class WaitOverlapAcceptance(unittest.TestCase):
    @staticmethod
    def timestamp(second):
        return "2026-01-01T00:00:%02d+00:00" % second

    def inputs(self):
        t = self.timestamp
        plan = dict(run_slots=2, jobs=[dict(id="a", seat="one"), dict(id="b", seat="two"),
                                      dict(id="c", seat="one")])
        attempts = {"a1":dict(job="a", claimed_at=t(1), ended_at=t(4)),
                    "b1":dict(job="b", claimed_at=t(2), ended_at=t(5)),
                    "c1":dict(job="c", claimed_at=t(6), ended_at=t(7))}
        waits = [dict(attempt="a1", job="a", start=t(1), end=t(1)),
                 dict(attempt="b1", job="b", start=t(2), end=t(2)),
                 dict(attempt="c1", job="c", start=t(0), end=t(6))]
        return plan, attempts, waits

    def test_disjoint_categories_count_same_seat_and_capacity_once(self):
        plan, attempts, waits = self.inputs()
        observed = bottlenecks.wait_overlap(plan, attempts, waits, True, 0)
        self.assertEqual(observed["coverage"], "complete")
        self.assertEqual(observed["total_ms"], 6000)
        self.assertEqual(observed["same_seat_only_ms"], 1000)
        self.assertEqual(observed["both_ms"], 2000)
        self.assertEqual(observed["run_capacity_only_ms"], 0)
        self.assertEqual(observed["neither_ms"], 3000)
        self.assertEqual(observed["causation"], "not-established")

    def test_projection_uses_event_anchors_and_claim_records(self):
        plan, attempts, _ = self.inputs()
        plan.update(project_slots=2, workspace_slots=2)
        for job in plan["jobs"]:
            job["needs"] = []
        for attempt in attempts.values():
            attempt["dispatched_at"] = attempt["claimed_at"]
        t = self.timestamp
        events = [dict(kind="run-started", job=None, details={}, at=t(0), id="start"),
                  dict(kind="attempt-started", attempt="a1", job="a", details={}, at=t(1), id="a"),
                  dict(kind="attempt-started", attempt="b1", job="b", details={}, at=t(2), id="b"),
                  dict(kind="attempt-started", attempt="c1", job="c", details={}, at=t(6), id="c")]
        result = bottlenecks.project(plan, events, attempts, {}, True)["wait_overlap"]
        self.assertEqual(result["coverage"], "complete")
        self.assertEqual(result["total_ms"], 9000)
        self.assertEqual(result["same_seat_only_ms"], 1000)
        self.assertEqual(result["both_ms"], 2000)
        self.assertEqual(result["neither_ms"], 6000)

    def test_last_prerequisite_and_overlapping_pinned_tool(self):
        plan, attempts, windows = self.inputs()
        t = self.timestamp
        for job in plan["jobs"]:
            job["tool_sha256"] = "1" * 64
        for item in attempts.values():
            item.update(dispatched_at=item["claimed_at"], state="passed")
        for window in windows:
            window["start"] = t(5 if window["job"] == "c" else 0)
        graph = dict(a=[], b=[], c=["a", "b"])
        path = bottlenecks.observed_path(graph, attempts, windows, [t(0)], True)
        self.assertEqual(path["jobs"], ["b", "c"])
        self.assertEqual(path["elapsed_ms"], 7000)
        self.assertEqual(sum(step["active_ms"] + step["wait_ms"] for step in path["steps"]), 7000)
        self.assertEqual(bottlenecks.tool_overlap(plan, attempts, True)[0]["overlap_ms"], 2000)
        for admissions in ([], [t(0), t(1)]):
            self.assertIsNone(bottlenecks.observed_path(graph, attempts, windows, admissions, True)["elapsed_ms"])
        attempts["a1"]["ended_at"] = None
        self.assertIsNone(bottlenecks.observed_path(graph, attempts, windows, [t(0)], True)["elapsed_ms"])

    def test_contention_excludes_other_seats_and_preparation(self):
        plan, attempts, waits = self.inputs()
        for job in plan["jobs"]:
            job.update(kind="tool", tool_sha256="a"*64)
        for item in attempts.values():
            item.update(dispatched_at=item["claimed_at"])
        attempts["a1"]["dispatched_at"] = self.timestamp(3)
        observed = bottlenecks.tool_waits(plan, attempts, waits, True)
        self.assertEqual((observed["wait_ms"], observed["affected"]), (1000, 1))
        self.assertEqual(observed["internal_queue"], "unknown")
        plan["jobs"][2]["tool_sha256"] = "b"*64
        self.assertEqual(bottlenecks.tool_waits(plan, attempts, waits, True)["wait_ms"], 0)
        attempts["a1"]["dispatched_at"] = None
        self.assertIsNone(bottlenecks.tool_waits(plan, attempts, waits, True)["wait_ms"])

    def test_failure_links_do_not_cross_retry_or_optional_member(self):
        plan = dict(jobs=[dict(id="a", needs=[]), dict(id="b", needs=[]),
                          dict(id="c", needs=["a","b"], quorum=dict(members=["b"]))])
        def event(key, job, kind):
            return dict(id=key, job=job, kind=kind, details=dict(reason="A prerequisite did not pass"))
        records = [event("one", "a", "attempt-failed"), event("two", "b", "attempt-failed"),
                   event("three", "c", "job-blocked"), event("four", "a", "attempt-started"),
                   event("five", "c", "job-blocked")]
        result = bottlenecks.failure_links(plan, records, True)
        self.assertEqual([link["event"] for link in result["links"]], ["three"])
        self.assertEqual([item["event"] for item in result["links"][0]["prerequisites"]], ["one"])
        self.assertEqual(result["unresolved"], 1)
        self.assertFalse(bottlenecks.failure_links(plan, records, False)["links"])

    def test_missing_replayed_or_invalid_claim_proof_fails_closed(self):
        plan, attempts, waits = self.inputs()
        variants = [(plan, attempts, waits[:-1], True, 0),
                    (plan, attempts, waits, False, 0),
                    (plan, attempts, waits, True, 1),
                    (plan, attempts, waits[:2] + [waits[0]], True, 0),
                    (dict(plan, run_slots=1), attempts, waits, True, 0),
                    (plan, dict(attempts, b1=dict(attempts["b1"], job="a")),
                     [waits[0], dict(waits[1], job="a"), waits[2]], True, 0),
                    (plan, dict(attempts, b1=dict(attempts["b1"], ended_at=None)), waits, True, 0),
                    (plan, attempts, waits[:2] + [dict(waits[2], end=self.timestamp(5))], True, 0)]
        for args in variants:
            with self.subTest(args=args):
                observed = bottlenecks.wait_overlap(*args)
                self.assertEqual(observed["coverage"], "partial")
                self.assertIsNone(observed["total_ms"])
                self.assertIsNone(observed["same_seat_only_ms"])
                self.assertIsNone(observed["run_capacity_only_ms"])
                self.assertIsNone(observed["both_ms"])
                self.assertIsNone(observed["neither_ms"])
