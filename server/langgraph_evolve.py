"""5-Node LangGraph RSI Evolution Graph with SqliteSaver Checkpointing & HITL Interrupt."""
from __future__ import annotations

import copy
import sqlite3
from pathlib import Path
from typing import Any, TypedDict

from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt

from .agent_eval import (
    DESCRIPTIONS,
    TRIES,
    _cases,
    _fork,
    _learn_weights,
    _proposal_counts,
    _score,
    evaluate,
)


class EvolveState(TypedDict, total=False):
    strategy: dict[str, Any]
    browser_evidence: dict[str, Any] | None
    require_hitl: bool
    approved: bool | None
    trace: list[str]
    failures: list[dict[str, Any]]
    calibration: list[dict[str, Any]]
    weights: dict[str, float]
    adaptation_rows: list[dict[str, Any]]
    browser_rows: list[dict[str, Any]]
    old_strategy: dict[str, Any]
    old_log: list[dict[str, Any]]
    candidate_strategy: dict[str, Any]
    new_log: list[dict[str, Any]]
    final_strategy: dict[str, Any]
    report: dict[str, Any]


def replay_failures(state: EvolveState) -> dict[str, Any]:
    """Node 1: Replay training cases against baseline strategy."""
    base = copy.deepcopy(state["strategy"])
    train = _cases("training")
    failures = evaluate(base, train)
    return {
        "strategy": base,
        "failures": failures,
        "trace": [*state.get("trace", []), "replay_failures"],
    }


def learn_weights(state: EvolveState) -> dict[str, Any]:
    """Node 2: Learn Laplace-smoothed cross-case repair weights on validation split."""
    base = state["strategy"]
    valid = _cases("validation")
    weights, calibration = _learn_weights(base, state["failures"], valid)
    return {
        "weights": weights,
        "calibration": calibration,
        "trace": [*state.get("trace", []), "learn_weights"],
    }


def ab_fork_trials(state: EvolveState) -> dict[str, Any]:
    """Node 3: Run A/B fork trials comparing prior ranker vs. newly learned weights."""
    base = state["strategy"]
    prior = base.get("improver", {})
    adapt = _cases("adaptation")
    adaptation_rows = evaluate(base, adapt)
    evidence = state.get("browser_evidence")
    browser_rows: list[dict[str, Any]] = []
    if (
        evidence
        and evidence.get("status") == "failed"
        and evidence.get("finding") == "unreconciled_commit"
    ):
        browser_rows.append(
            {
                "id": "browser-" + str(evidence.get("revision", "unknown")),
                "prompt": "浏览器注入领券回包丢失",
                "passed": False,
                "observation": "超时核对失败：服务端发券已成功，页面未确认结果",
            }
        )
    adaptation_rows.extend(browser_rows)
    old, old_log = _fork(base, prior.get("weights", {}), adaptation_rows, adapt)
    child, new_log = _fork(base, state["weights"], adaptation_rows, adapt)
    changed = child != base or state["weights"] != prior.get("weights", {})
    child["version"] = base.get("version", 0) + int(changed)
    child["improver"] = {
        "weights": state["weights"],
        "generation": prior.get("generation", 0) + int(state["weights"] != prior.get("weights", {})),
    }
    return {
        "adaptation_rows": adaptation_rows,
        "browser_rows": browser_rows,
        "old_strategy": old,
        "old_log": old_log,
        "candidate_strategy": child,
        "new_log": new_log,
        "trace": [*state.get("trace", []), "ab_fork_trials"],
    }


def hitl_approval_gate(state: EvolveState) -> dict[str, Any]:
    """Node 4: Human-in-the-Loop interrupt gate before promoting candidate strategy."""
    if not state.get("require_hitl", False):
        return {
            "approved": True,
            "trace": [*state.get("trace", []), "hitl_approval_gate"],
        }
    decision = interrupt(
        {
            "type": "hitl_promotion_approval",
            "candidateFlags": [x["candidate"] for x in state["new_log"] if x["accepted"]],
            "weightsBefore": state["strategy"].get("improver", {}).get("weights", {}),
            "weightsAfter": state["weights"],
            "newTrials": state["new_log"],
            "oldTrials": state["old_log"],
            "calibration": state["calibration"],
        }
    )
    approved = bool(decision.get("approved", False)) if isinstance(decision, dict) else bool(decision)
    return {
        "approved": approved,
        "trace": [*state.get("trace", []), "hitl_approval_gate"],
    }


def promote_and_verify(state: EvolveState) -> dict[str, Any]:
    """Node 5: Promote candidate if approved (or keep baseline if rejected) and verify on hidden split."""
    base = state["strategy"]
    approved = state.get("approved", True)
    child = state["candidate_strategy"] if approved else copy.deepcopy(base)
    old = state["old_strategy"]
    prior = base.get("improver", {})
    hidden = _cases("hidden")
    before_rows, after_rows, old_rows = [evaluate(s, hidden) for s in (base, child, old)]
    failures = state["failures"]
    failrows = [row for row in failures if not row["passed"]]
    new_log = state["new_log"]
    accepted = [DESCRIPTIONS[x["candidate"]] for x in new_log if x["accepted"]] if approved else []
    promo_detail = (
        ("、".join(accepted) if accepted else "本轮无新策略晋升")
        if approved
        else "人工审批已拒绝晋升，保留原基线策略"
    )
    report = {
        "before": _score(before_rows),
        "after": _score(after_rows),
        "total": len(hidden),
        "steps": [
            {
                "title": "回放失败轨迹",
                "detail": f"开发集 {len(failures)} 项，有 {len(failrows)} 项失败。"
                + (failrows[0]["prompt"] + " → " + failrows[0]["observation"] if failrows else ""),
            },
            {
                "title": "调整候选优先级",
                "detail": f"逐个试验 {len(state['calibration'])} 个有界候选，按验证集净收益与开发集故障数更新排序权重。",
            },
            {
                "title": "晋升并离线验收",
                "detail": promo_detail + f"。隐藏集 {_score(before_rows)}/{len(hidden)} → {_score(after_rows)}/{len(hidden)}。",
            },
        ],
        "failures": failrows + state["browser_rows"],
        "rankingInputs": _proposal_counts(state["adaptation_rows"]),
        "calibration": state["calibration"],
        "weightsBefore": prior.get("weights", {}),
        "weightsAfter": state["weights"] if approved else prior.get("weights", {}),
        "comparison": {
            "baseline": _score(before_rows),
            "oldImprover": _score(old_rows),
            "newImprover": _score(after_rows),
            "total": len(hidden),
            "oldTrials": state["old_log"],
            "newTrials": new_log,
            "budgetPerBranch": TRIES,
            "calibrationTrials": len(state["calibration"]),
            "protocol": "同一初始生成策略，各最多验证两个候选；校准候选的额外成本单列。确定性规则与模拟领券回执，不调用模型。",
        },
        "hiddenCases": [
            {"id": a["id"], "before": b["passed"], "after": a["passed"]}
            for b, a in zip(before_rows, after_rows)
        ],
    }
    return {
        "final_strategy": child,
        "report": report,
        "trace": [*state.get("trace", []), "promote_and_verify"],
    }


GRAPH_TOPOLOGY = {
    "nodes": [
        {"id": "replay_failures", "label": "1. 回放失败轨迹", "desc": "Training Split Failure Replay"},
        {"id": "learn_weights", "label": "2. 学习排序权重", "desc": "Laplace-Smoothed Calibration"},
        {"id": "ab_fork_trials", "label": "3. A/B 分叉试验", "desc": "Old vs. Learned Ranker Fork"},
        {"id": "hitl_approval_gate", "label": "4. 人工审批断点 (HITL)", "desc": "LangGraph interrupt() Gate"},
        {"id": "promote_and_verify", "label": "5. 晋升与隐藏集验收", "desc": "Held-Out Guardrail Verify"},
    ],
    "edges": [
        ["replay_failures", "learn_weights"],
        ["learn_weights", "ab_fork_trials"],
        ["ab_fork_trials", "hitl_approval_gate"],
        ["hitl_approval_gate", "promote_and_verify"],
    ],
}


def build_evolve_graph(checkpointer=None):
    builder = StateGraph(EvolveState)
    builder.add_node("replay_failures", replay_failures)
    builder.add_node("learn_weights", learn_weights)
    builder.add_node("ab_fork_trials", ab_fork_trials)
    builder.add_node("hitl_approval_gate", hitl_approval_gate)
    builder.add_node("promote_and_verify", promote_and_verify)

    builder.add_edge(START, "replay_failures")
    builder.add_edge("replay_failures", "learn_weights")
    builder.add_edge("learn_weights", "ab_fork_trials")
    builder.add_edge("ab_fork_trials", "hitl_approval_gate")
    builder.add_edge("hitl_approval_gate", "promote_and_verify")
    builder.add_edge("promote_and_verify", END)
    return builder.compile(checkpointer=checkpointer)


def make_sqlite_checkpointer(db_path: str | Path = ":memory:") -> tuple[SqliteSaver, sqlite3.Connection]:
    conn = sqlite3.connect(str(db_path), check_same_thread=False)
    saver = SqliteSaver(conn)
    return saver, conn


def run_evolve_graph(
    strategy: dict[str, Any],
    browser_evidence: dict[str, Any] | None = None,
    *,
    require_hitl: bool = False,
    thread_id: str = "default",
    db_path: str | Path = ":memory:",
) -> dict[str, Any]:
    saver, conn = make_sqlite_checkpointer(db_path)
    try:
        graph = build_evolve_graph(checkpointer=saver)
        config = {"configurable": {"thread_id": thread_id}}
        out = graph.invoke(
            {
                "strategy": strategy,
                "browser_evidence": browser_evidence,
                "require_hitl": require_hitl,
                "trace": [],
            },
            config=config,
        )
        if "__interrupt__" in out:
            intr = out["__interrupt__"][0]
            return {
                "status": "awaiting_approval",
                "thread_id": thread_id,
                "trace": out.get("trace", []),
                "proposal": getattr(intr, "value", intr),
            }
        return {
            "status": "promoted",
            "thread_id": thread_id,
            "trace": out.get("trace", []),
            "strategy": out["final_strategy"],
            "report": out["report"],
        }
    finally:
        conn.close()


def resume_evolve_graph(
    thread_id: str,
    approved: bool,
    db_path: str | Path,
) -> dict[str, Any]:
    saver, conn = make_sqlite_checkpointer(db_path)
    try:
        graph = build_evolve_graph(checkpointer=saver)
        config = {"configurable": {"thread_id": thread_id}}
        out = graph.invoke(Command(resume={"approved": approved}), config=config)
        return {
            "status": "promoted" if approved else "rejected",
            "thread_id": thread_id,
            "trace": out.get("trace", []),
            "strategy": out["final_strategy"],
            "report": out["report"],
        }
    finally:
        conn.close()
