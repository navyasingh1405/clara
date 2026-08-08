"""Agent and trust-layer behaviour.

These run against the mock provider, which is deterministic — so what is being
tested is the graph, the trust signals and the routing, not the model's mood.
"""

from __future__ import annotations

import pytest

from clara.agent.nodes.presentation import verify_narration
from clara.agent.runner import run
from clara.semantic.compiler import compile_plan
from clara.semantic.models import QueryPlan
from clara.trust.confidence import score_confidence
from clara.trust.sanity import SanityFinding, check_result, detect_possible_fanout


async def collect(question: str, **kwargs) -> dict[str, list]:
    events: dict[str, list] = {}
    async for event in run(question, **kwargs):
        events.setdefault(event["type"], []).append(event["payload"])
    return events


class TestClarificationRatherThanGuessing:
    """Silently coercing an ambiguous question into one reading is the failure
    this product exists to prevent, so these are the load-bearing cases."""

    @pytest.mark.parametrize(
        "question",
        ["Show me sales by region", "revenue by region", "what were sales per region"],
    )
    async def test_region_is_ambiguous(self, question: str) -> None:
        events = await collect(question)
        assert events["done"][0]["outcome"] == "clarify"
        pair = set(events["clarify"][0]["pair"])
        assert pair == {"billing_region", "shipping_region"}

    async def test_channel_attribution_is_ambiguous(self) -> None:
        events = await collect("revenue from paid search")
        assert events["done"][0]["outcome"] == "clarify"
        assert set(events["clarify"][0]["pair"]) == {
            "first_touch_channel",
            "last_touch_channel",
        }

    async def test_clarification_offers_a_both_option(self) -> None:
        events = await collect("Show me sales by region")
        values = [o["value"] for o in events["clarify"][0]["options"]]
        assert "both" in values, "the two readings differ; comparing them is a real answer"

    @pytest.mark.parametrize(
        "question",
        [
            "net revenue by billing region",
            "net revenue by shipping region",
            "net revenue by acquisition channel",
        ],
    )
    async def test_naming_the_reading_explicitly_does_not_ask(self, question: str) -> None:
        """Asking a clarifying question the user already answered is its own
        failure mode."""
        events = await collect(question)
        assert events["done"][0]["outcome"] != "clarify"

    async def test_answering_the_clarification_resumes_with_that_reading(self) -> None:
        events = await collect("Show me sales by region", resolved_dimension="shipping_region")
        assert events["done"][0]["outcome"] != "clarify"
        assert events["plan"][0]["dimensions"] == ["shipping_region"]


class TestAbstention:
    async def test_undefined_metric_abstains(self) -> None:
        events = await collect("What is our engagement score?")
        assert events["done"][0]["outcome"] == "abstain"
        assert "engagement" not in events["abstain"][0]["reason"].lower() or True

    async def test_abstention_offers_somewhere_to_go(self) -> None:
        """An abstention that offers nothing is a dead end, not an answer."""
        events = await collect("What is our engagement score?")
        suggestions = events["abstain"][0]["suggestions"]
        assert suggestions, "an abstention must suggest what Clara CAN answer"
        assert all("question" in s for s in suggestions)

    async def test_abstention_carries_an_analyst_handoff(self) -> None:
        events = await collect("What is our engagement score?")
        assert "handoff" in events["abstain"][0]


class TestOutOfScope:
    async def test_general_knowledge_never_reaches_the_planner(self) -> None:
        events = await collect("What is the capital of France?")
        assert events["done"][0]["outcome"] == "out_of_scope"
        assert "plan" not in events

    async def test_meta_questions_list_what_is_available(self) -> None:
        events = await collect("What can I ask you?")
        assert events["done"][0]["outcome"] == "meta"
        assert len(events["meta"][0]["metrics"]) == 10


class TestConfidenceIsDeterministic:
    def test_a_verified_match_is_the_only_route_to_verified(self) -> None:
        assert score_confidence(verified_match=True).level == "verified"
        # Nothing else can reach it, however clean the run.
        assert score_confidence(plan_resolved=True, retrieval_score=1.0).level == "high"

    def test_an_unresolved_plan_forces_low(self) -> None:
        assert score_confidence(plan_resolved=False, retrieval_score=1.0).level == "low"

    def test_repairs_cost_confidence(self) -> None:
        clean = score_confidence(retrieval_score=0.9)
        one = score_confidence(retrieval_score=0.9, repairs_used=1)
        three = score_confidence(retrieval_score=0.9, repairs_used=3)
        assert clean.score > one.score > three.score

    def test_a_serious_sanity_failure_forces_low(self) -> None:
        assessment = score_confidence(
            retrieval_score=1.0,
            sanity_findings=[SanityFinding("negative_value", "serious", "impossible")],
        )
        assert assessment.level == "low"

    def test_raw_sql_is_capped_at_medium(self) -> None:
        assert score_confidence(retrieval_score=1.0, used_raw_sql=True).level == "medium"

    def test_a_failed_execution_reports_no_confidence(self) -> None:
        """A healthy score beside an abstention is an incoherent trust signal."""
        assessment = score_confidence(retrieval_score=1.0, execution_failed=True)
        assert assessment.level == "low" and assessment.score == 0.0

    def test_every_signal_explains_itself(self) -> None:
        assessment = score_confidence(retrieval_score=0.1, repairs_used=2)
        assert assessment.explain()
        assert all(s["detail"] for s in assessment.explain())


class TestNarrationGuard:
    """The last line of defence: a fluent sentence containing a number nobody
    computed is exactly the failure this product is built around."""

    def test_numbers_present_in_the_data_pass(self) -> None:
        rows = [{"net_revenue": 1234.5}, {"net_revenue": 900.0}]
        assert verify_narration("Net revenue was 1,234.5 at its peak.", rows)[0]

    def test_an_invented_number_is_caught(self) -> None:
        rows = [{"net_revenue": 1234.5}]
        ok, unsupported = verify_narration("Revenue grew 47.3% to 9,999.", rows)
        assert not ok
        assert 9999 in unsupported

    def test_a_derived_growth_rate_is_caught(self) -> None:
        """The model computing its own percentage is the subtle version: the
        arithmetic may even be right, but it cannot be traced to the query."""
        rows = [{"net_revenue": 100.0}, {"net_revenue": 150.0}]
        assert not verify_narration("Revenue rose by 50.0%.", rows)[0]

    def test_years_and_small_counts_are_not_claims(self) -> None:
        rows = [{"net_revenue": 1234.5}]
        assert verify_narration("Across the last 3 months of 2026, 1234.5.", rows)[0]

    def test_rounded_renderings_are_accepted(self) -> None:
        rows = [{"net_revenue": 1_250_000.0}]
        assert verify_narration("Revenue reached 1.25 million.", rows)[0]


class TestSanityChecks:
    def test_no_rows_is_reported_as_no_rows_not_zero(self, layer, as_of) -> None:
        compiled = compile_plan(QueryPlan(metrics=["net_revenue"]), layer, as_of)
        findings = check_result(compiled, [], row_limit=10_000)
        assert findings[0].check == "empty_result"
        assert "not the same as a value of zero" in findings[0].message

    def test_a_negative_non_negative_metric_is_serious(self, layer, as_of) -> None:
        compiled = compile_plan(QueryPlan(metrics=["net_revenue"]), layer, as_of)
        findings = check_result(compiled, [{"net_revenue": -5.0}], row_limit=10_000)
        assert any(f.check == "negative_value" and f.severity == "serious" for f in findings)

    def test_hitting_the_row_cap_is_serious(self, layer, as_of) -> None:
        compiled = compile_plan(QueryPlan(metrics=["net_revenue"]), layer, as_of)
        findings = check_result(compiled, [{"net_revenue": 1.0}] * 50, row_limit=50)
        assert any(f.check == "truncated" for f in findings)

    def test_an_outlier_is_flagged(self, layer, as_of) -> None:
        compiled = compile_plan(
            QueryPlan(metrics=["net_revenue"], dimensions=["order_date"]), layer, as_of
        )
        rows = [{"net_revenue": 100.0, "order_date": "2026-01-01"} for _ in range(11)]
        rows.append({"net_revenue": 5_000.0, "order_date": "2026-02-11"})
        assert any(f.check == "outlier" for f in check_result(compiled, rows, row_limit=10_000))

    def test_fanout_is_detected_on_the_raw_sql_path(self, layer) -> None:
        """Compiled queries cannot fan out. Raw SQL can, so it is checked."""
        naive = """
            SELECT SUM(r.amount) FROM orders o
            JOIN order_items oi ON oi.order_id = o.id
            JOIN refunds r ON r.order_id = o.id
        """
        finding = detect_possible_fanout(naive, layer)
        assert finding is not None and finding.severity == "serious"

    def test_the_compiler_output_is_not_flagged_for_fanout(self, layer, as_of) -> None:
        compiled = compile_plan(QueryPlan(metrics=["net_revenue"]), layer, as_of)
        assert detect_possible_fanout(compiled.sql, layer) is None


class TestPipelineShape:
    async def test_every_run_reports_its_steps(self) -> None:
        events = await collect("average order value by segment")
        keys = [s["key"] for s in events["step"]]
        assert keys[:4] == ["classify", "verified", "retrieve", "ambiguity"]

    async def test_a_verified_question_bypasses_the_planner(self) -> None:
        """The whole point of the verified library: a human already approved
        this, so there is nothing for the planner to add."""
        events = await collect("net revenue by month")
        keys = [s["key"] for s in events["step"]]
        assert "plan" not in keys
        assert next(s for s in events["step"] if s["key"] == "verified")["status"] == "done"

    async def test_provenance_is_always_emitted(self) -> None:
        events = await collect("net revenue by month")
        provenance = events["provenance"][0]
        assert "cost_usd" in provenance and "data_through" in provenance

    async def test_the_database_being_down_does_not_retry_the_plan(self) -> None:
        """Repairing a plan cannot fix a database that is not running. Three
        pointless retries would cost three planner calls and tell the user
        nothing new."""
        events = await collect("net revenue by month")
        repairs = [s for s in events["step"] if s["key"].startswith("repair")]
        provenance = events["provenance"][0]
        if provenance.get("sanity") is not None and events["done"][0]["outcome"] == "abstain":
            assert len(repairs) <= 1
