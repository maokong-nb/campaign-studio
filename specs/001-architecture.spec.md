# Spec 001: Campaign Studio — LangGraph 5-Node RSI & HITL Governance

## 1. Context & Problem Statement
Unsupervised self-improvement of agent rule rankers risks silent regressions; monolithic evolution scripts cannot pause for human sign-off or recover from mid-run failures.

## 2. Goals & Non-Goals
- **Goals**:
  - Refactor `evolve_strategy` into an explicit 5-node LangGraph `StateGraph` (`replay_failures → learn_weights → ab_fork_trials → hitl_approval_gate → promote_and_verify`).
  - Persist checkpoints in `SqliteSaver` and pause via `interrupt()` before rule promotion.
  - Guarantee byte-for-byte parity with legacy `evolve_strategy` when `require_hitl=False`.
  - Expose evolution audit history (`/api/agent/evolve/history`) and `/rsi` governance console.

## 3. API Contracts
- `POST /api/agent/evolve/propose` → pauses at `hitl_approval_gate`, returning `thread_id` and A/B trial gains.
- `POST /api/agent/evolve/decide` → resumes via `Command(resume=...)` to promote or safely reject.
- `GET /api/agent/evolve/history` → returns `SqliteSaver` DB status & version audit trail.

## 4. Acceptance Criteria (CI Gate)
- `python -m pytest -q server/test_api.py server/agent_test.py server/test_langgraph_evolve.py` must pass 100% (`32 passed, 7 subtests`).
