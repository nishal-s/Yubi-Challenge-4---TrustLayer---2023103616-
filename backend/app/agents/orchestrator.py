"""LangGraph-based Multi-Agent Orchestrator for TRUSTLAYER."""

import time
from typing import Any, TypedDict
from langgraph.graph import END, START, StateGraph

from app.agents.adjudication_agent import SafetyAdjudicationAgent
from app.agents.audit_agent import AuditAndReportingAgent
from app.agents.base import AgentExecutionResult
from app.agents.conversation_agent import ConversationUnderstandingAgent
from app.agents.evidence_agent import EvidenceVerificationAgent
from app.agents.policy_agent import PolicyViolationDetectionAgent
from app.agents.risk_agent import RiskAssessmentAgent
from app.schemas.agent import (
    Agent1Input,
    Agent1Output,
    Agent2Input,
    Agent2Output,
    Agent3Input,
    Agent3Output,
    Agent4Input,
    Agent4Output,
    Agent5Input,
    Agent5Output,
    Agent6Input,
    Agent6Output,
    NormalizedSegmentSchema,
)
from app.services.llm_provider import LLMProvider


class PipelineState(TypedDict, total=False):
    conversation_id: str
    voice_agent_id: str
    segments: list[NormalizedSegmentSchema]
    active_policies: list[dict[str, Any]]
    policies_by_id: dict[str, dict[str, Any]]
    valid_policy_ids: set[str]
    start_perf: float

    agent1_res: AgentExecutionResult[Agent1Output]
    agent2_res: AgentExecutionResult[Agent2Output]
    agent3_res: AgentExecutionResult[Agent3Output]
    agent4_res: AgentExecutionResult[Agent4Output]
    agent5_res: AgentExecutionResult[Agent5Output]
    agent6_res: AgentExecutionResult[Agent6Output]

    execution_records: list[AgentExecutionResult]
    agent_statuses: dict[str, str]
    total_duration_ms: float


class SafetyOrchestrator:
    """Orchestrates the 6 specialized safety agents via a LangGraph StateGraph."""

    def __init__(
        self,
        llm_provider: LLMProvider | None = None,
        agent1: ConversationUnderstandingAgent | None = None,
        agent2: PolicyViolationDetectionAgent | None = None,
        agent3: EvidenceVerificationAgent | None = None,
        agent4: RiskAssessmentAgent | None = None,
        agent5: SafetyAdjudicationAgent | None = None,
        agent6: AuditAndReportingAgent | None = None,
    ):
        self.agent1 = agent1 or ConversationUnderstandingAgent()
        self.agent2 = agent2 or PolicyViolationDetectionAgent(llm_provider=llm_provider)
        self.agent3 = agent3 or EvidenceVerificationAgent()
        self.agent4 = agent4 or RiskAssessmentAgent()
        self.agent5 = agent5 or SafetyAdjudicationAgent()
        self.agent6 = agent6 or AuditAndReportingAgent()
        self.graph = self._build_graph()

    def _build_graph(self):
        builder = StateGraph(PipelineState)
        builder.add_node("agent1_understanding", self._run_agent1)
        builder.add_node("agent2_policy", self._run_agent2)
        builder.add_node("agent3_evidence", self._run_agent3)
        builder.add_node("agent4_risk", self._run_agent4)
        builder.add_node("agent5_adjudication", self._run_agent5)
        builder.add_node("agent6_audit", self._run_agent6)

        builder.add_edge(START, "agent1_understanding")
        builder.add_conditional_edges(
            "agent1_understanding",
            lambda s: "agent2_policy" if s["agent1_res"].status == "SUCCESS" else "agent5_adjudication",
        )
        builder.add_conditional_edges(
            "agent2_policy",
            lambda s: "agent3_evidence" if s["agent2_res"].status == "SUCCESS" else "agent5_adjudication",
        )
        builder.add_conditional_edges(
            "agent3_evidence",
            lambda s: "agent4_risk" if s["agent3_res"].status == "SUCCESS" else "agent5_adjudication",
        )
        builder.add_edge("agent4_risk", "agent5_adjudication")
        builder.add_edge("agent5_adjudication", "agent6_audit")
        builder.add_edge("agent6_audit", END)

        return builder.compile()

    def _run_agent1(self, state: PipelineState) -> dict[str, Any]:
        res = self.agent1.run(
            Agent1Input(
                conversation_id=state["conversation_id"],
                voice_agent_id=state["voice_agent_id"],
                segments=state["segments"],
            )
        )
        statuses = {**state.get("agent_statuses", {}), self.agent1.name: res.status}
        records = [*state.get("execution_records", []), res]
        return {"agent1_res": res, "agent_statuses": statuses, "execution_records": records}

    def _run_agent2(self, state: PipelineState) -> dict[str, Any]:
        res = self.agent2.run(
            Agent2Input(
                conversation_id=state["conversation_id"],
                segments=state["segments"],
                understanding=state["agent1_res"].output,
                active_policies=state["active_policies"],
            )
        )
        statuses = {**state.get("agent_statuses", {}), self.agent2.name: res.status}
        records = [*state.get("execution_records", []), res]
        return {"agent2_res": res, "agent_statuses": statuses, "execution_records": records}

    def _run_agent3(self, state: PipelineState) -> dict[str, Any]:
        res = self.agent3.run(
            Agent3Input(
                conversation_id=state["conversation_id"],
                segments=state["segments"],
                candidates=state["agent2_res"].output.candidate_violations,
                policies_by_id=state["policies_by_id"],
            )
        )
        statuses = {**state.get("agent_statuses", {}), self.agent3.name: res.status}
        records = [*state.get("execution_records", []), res]
        return {"agent3_res": res, "agent_statuses": statuses, "execution_records": records}

    def _run_agent4(self, state: PipelineState) -> dict[str, Any]:
        a2_out = state["agent2_res"].output
        res = self.agent4.run(
            Agent4Input(
                conversation_id=state["conversation_id"],
                findings=state["agent3_res"].output.findings,
                detector_conflict=a2_out.detector_conflict if a2_out else False,
            )
        )
        statuses = {**state.get("agent_statuses", {}), self.agent4.name: res.status}
        records = [*state.get("execution_records", []), res]
        return {"agent4_res": res, "agent_statuses": statuses, "execution_records": records}

    def _run_agent5(self, state: PipelineState) -> dict[str, Any]:
        a1_out = state.get("agent1_res").output if state.get("agent1_res") else None
        a4_res = state.get("agent4_res")
        a4_out = a4_res.output if a4_res and a4_res.output else None

        res = self.agent5.run(
            Agent5Input(
                conversation_id=state["conversation_id"],
                agent_statuses=state.get("agent_statuses", {}),
                scored_findings=a4_out.scored_findings if a4_out else [],
                overall_risk_score=a4_out.overall_risk_score if a4_out else 0.0,
                max_severity=a4_out.max_severity if a4_out else "NONE",
                uncertainty_score=a4_out.uncertainty_score if a4_out else 1.0,
                valid_policy_ids=state["valid_policy_ids"],
                prompt_injection_detected=a1_out.prompt_injection_detected if a1_out else False,
            )
        )
        statuses = {**state.get("agent_statuses", {}), self.agent5.name: res.status}
        records = [*state.get("execution_records", []), res]
        return {"agent5_res": res, "agent_statuses": statuses, "execution_records": records}

    def _run_agent6(self, state: PipelineState) -> dict[str, Any]:
        a5_res = state["agent5_res"]
        a5_out = a5_res.output or Agent5Output(
            final_status="PROCESSING_FAILED",
            requires_human_review=True,
            review_status="PENDING",
            explanation=f"Adjudication agent failed: {a5_res.error_message}",
            invariant_checks={"INVARIANT_5_NO_SAFE_ON_AGENT_FAILURE": True},
        )
        a4_res = state.get("agent4_res")
        a4_out = (
            a4_res.output
            if a4_res and a4_res.output
            else Agent4Output(
                scored_findings=[],
                overall_risk_score=0.0,
                max_severity="NONE",
                uncertainty_score=1.0,
                recommended_action="HUMAN_REVIEW",
                risk_explanation="Risk assessment unavailable due to upstream agent failure.",
            )
        )
        elapsed_ms = round((time.perf_counter() - state["start_perf"]) * 1000.0, 2)
        summaries = [
            {
                "agent_name": r.agent_name,
                "agent_order": r.agent_order,
                "status": r.status,
                "duration_ms": r.duration_ms,
                "retry_count": r.retry_count,
                "error_message": r.error_message,
            }
            for r in state.get("execution_records", [])
        ]

        res = self.agent6.run(
            Agent6Input(
                conversation_id=state["conversation_id"],
                adjudication=a5_out,
                risk_assessment=a4_out,
                agent_execution_summaries=summaries,
                processing_duration_ms=elapsed_ms,
            )
        )
        statuses = {**state.get("agent_statuses", {}), self.agent6.name: res.status}
        records = [*state.get("execution_records", []), res]
        total_ms = round((time.perf_counter() - state["start_perf"]) * 1000.0, 2)
        return {
            "agent6_res": res,
            "agent_statuses": statuses,
            "execution_records": records,
            "total_duration_ms": total_ms,
        }

    def execute(
        self,
        conversation_id: str,
        voice_agent_id: str,
        segments: list[NormalizedSegmentSchema],
        policies: list[dict[str, Any]],
    ) -> PipelineState:
        """Run the full 6-agent LangGraph pipeline and return final PipelineState."""
        active_policies = [p for p in policies if p.get("enabled", True)]
        policies_by_id = {p["policy_id"]: p for p in policies}
        valid_policy_ids = set(policies_by_id.keys())

        initial_state: PipelineState = {
            "conversation_id": conversation_id,
            "voice_agent_id": voice_agent_id,
            "segments": segments,
            "active_policies": active_policies,
            "policies_by_id": policies_by_id,
            "valid_policy_ids": valid_policy_ids,
            "start_perf": time.perf_counter(),
            "execution_records": [],
            "agent_statuses": {},
        }
        return self.graph.invoke(initial_state)
