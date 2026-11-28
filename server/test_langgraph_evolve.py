"""Tests for 5-node LangGraph RSI evolution, SqliteSaver checkpointing, and HITL interrupt."""
import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from fastapi.testclient import TestClient

from server.agent_engine import initial_strategy
from server.agent_eval import evolve_strategy
from server.langgraph_evolve import (
    GRAPH_TOPOLOGY,
    resume_evolve_graph,
    run_evolve_graph,
)
from server.main import create_app


class LangGraphEvolveTests(unittest.TestCase):
    def test_non_hitl_matches_legacy_evolve_byte_for_byte(self):
        base = initial_strategy()
        legacy_strategy, legacy_report = evolve_strategy(base)
        lg = run_evolve_graph(base, require_hitl=False, thread_id="parity-1")
        self.assertEqual(lg["status"], "promoted")
        self.assertEqual(lg["strategy"], legacy_strategy)
        self.assertEqual(
            json.dumps(lg["report"], sort_keys=True, ensure_ascii=False),
            json.dumps(legacy_report, sort_keys=True, ensure_ascii=False),
        )

    def test_graph_trace_covers_all_five_nodes(self):
        lg = run_evolve_graph(initial_strategy(), require_hitl=False, thread_id="trace-1")
        self.assertEqual(
            lg["trace"],
            [
                "replay_failures",
                "learn_weights",
                "ab_fork_trials",
                "hitl_approval_gate",
                "promote_and_verify",
            ],
        )
        self.assertEqual(len(GRAPH_TOPOLOGY["nodes"]), 5)

    def test_hitl_interrupt_and_approve_with_sqlite_checkpoint(self):
        with TemporaryDirectory() as tmp:
            ckpt = Path(tmp) / "ckpt.db"
            base = initial_strategy()
            proposed = run_evolve_graph(base, require_hitl=True, thread_id="hitl-ok", db_path=ckpt)
            self.assertEqual(proposed["status"], "awaiting_approval")
            self.assertIn("proposal", proposed)
            self.assertTrue(proposed["proposal"]["candidateFlags"])
            self.assertEqual(proposed["trace"], ["replay_failures", "learn_weights", "ab_fork_trials"])

            resumed = resume_evolve_graph("hitl-ok", approved=True, db_path=ckpt)
            self.assertEqual(resumed["status"], "promoted")
            self.assertGreater(resumed["report"]["after"], resumed["report"]["before"])
            self.assertEqual(resumed["trace"][-2:], ["hitl_approval_gate", "promote_and_verify"])

    def test_hitl_reject_keeps_baseline_strategy_unchanged(self):
        with TemporaryDirectory() as tmp:
            ckpt = Path(tmp) / "ckpt.db"
            base = initial_strategy()
            proposed = run_evolve_graph(base, require_hitl=True, thread_id="hitl-no", db_path=ckpt)
            self.assertEqual(proposed["status"], "awaiting_approval")

            resumed = resume_evolve_graph("hitl-no", approved=False, db_path=ckpt)
            self.assertEqual(resumed["status"], "rejected")
            self.assertEqual(resumed["strategy"], base)
            self.assertEqual(resumed["report"]["before"], resumed["report"]["after"])

    def test_http_propose_and_decide_endpoints(self):
        with TemporaryDirectory() as tmp:
            app = create_app(f"sqlite:///{Path(tmp) / 'studio.db'}")
            with TestClient(app) as client:
                topo = client.get("/api/agent/graph").json()
                self.assertEqual(len(topo["nodes"]), 5)

                state0 = client.get("/api/state").json()
                rev = state0["revision"]
                prop = client.post("/api/agent/evolve/propose", json={"revision": rev}).json()
                self.assertEqual(prop["status"], "awaiting_approval")
                tid = prop["thread_id"]

                decided = client.post(
                    "/api/agent/evolve/decide",
                    json={"revision": rev, "thread_id": tid, "approved": True},
                ).json()
                self.assertEqual(decided["status"], "promoted")
                self.assertGreater(decided["report"]["after"], decided["report"]["before"])

                hist = client.get("/api/agent/evolve/history").json()
                self.assertTrue(hist["ckpt_exists"])
                self.assertGreater(hist["ckpt_size_bytes"], 0)
                self.assertTrue(any("LangGraph HITL" in v["note"] for v in hist["versions"]))


if __name__ == "__main__":
    unittest.main()
