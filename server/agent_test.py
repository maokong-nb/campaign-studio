import copy
import io
import json
import os
import unittest
from datetime import datetime
from unittest.mock import patch

from .agent_engine import SHANGHAI, evolve, initial_strategy, plan, rule_plan
from .agent_eval import BASE, NOW, _cases


class PlannerTests(unittest.TestCase):
    def apply(self, prompt, selected=None, strategy=None, now=NOW):
        return rule_plan(BASE, prompt, selected, strategy or initial_strategy(), now=now)

    def test_generate_compound(self):
        config, note = self.apply("生成一个周五晚八点开始的会员专享活动页，满两百减三十，限量五百张")
        self.assertEqual(config["startsAt"], "2026-11-20T20:00:00+08:00")
        self.assertEqual((config["threshold"], config["discount"], config["stock"]), (200, 30, 500))
        self.assertTrue(config["membersOnly"])
        self.assertIn("开始时间", note)

    def test_members_day_end_to_end_brief(self):
        brief = "做一个周五晚 8 点开始的会员日活动页。会员能领一张满 200 减 30 的券，每人限领一次。领完之后，按钮变成“去选商品”。"
        config, note = self.apply(brief)
        self.assertEqual(config["title"], "会员日")
        self.assertEqual(config["startsAt"], "2026-11-20T20:00:00+08:00")
        self.assertEqual((config["threshold"], config["discount"]), (200, 30))
        self.assertEqual(config["claimedLabel"], "去选商品")
        self.assertTrue(config["membersOnly"])
        self.assertIn("每人限领一次", note)
        cfg, _ = self.apply("把页面标题改为「会员日」")
        self.assertEqual(cfg, {**BASE, "title": "会员日"})
        for field in ("claimLabel", "claimedLabel"):
            cfg, _ = self.apply("把文案改成去逛会场", field)
            self.assertEqual(cfg, {**BASE, field: "去逛会场"})

    def test_exact_canvas_example(self):
        cfg, _ = self.apply("把优惠券改成满 300 减 50，库存 600 张")
        self.assertEqual((cfg["stock"], cfg["threshold"], cfg["discount"]), (600, 300, 50))

    def test_decimal_money(self):
        cfg, _ = self.apply("满 100.80 减 9.90")
        self.assertEqual(cfg["threshold"], 100.8)
        self.assertEqual(cfg["discount"], 9.9)

    def test_future_friday(self):
        friday_night = datetime(2026, 11, 20, 21, tzinfo=SHANGHAI)
        cfg, _ = self.apply("周五晚上八点半开抢", now=friday_night)
        self.assertEqual(cfg["startsAt"], "2026-11-27T20:30:00+08:00")
        with self.assertRaisesRegex(ValueError, "已过"):
            self.apply("本周五晚上八点开抢", now=friday_night)

    def test_selected_label_preserves_siblings(self):
        cfg, _ = self.apply("改成「去逛会场」", "claimedLabel")
        self.assertEqual(cfg, {**BASE, "claimedLabel": "去逛会场"})
        with self.assertRaisesRegex(ValueError, "组件选择"):
            self.apply("满 300 减 50", "claimLabel")

    def test_explicit_copy(self):
        self.assertEqual(self.apply("活动标题改为「周五会员专场」")[0]["title"], "周五会员专场")
        self.assertEqual(self.apply("领券按钮文案改为「立即抢券」")[0]["claimLabel"], "立即抢券")
        self.assertEqual(self.apply("把领取后的按钮改成去逛会场")[0]["claimedLabel"], "去逛会场")

    def test_unknown_or_mixed_intents_reject_atomically(self):
        for prompt in (
            "库存 300，再接入短信",
            "标题颜色改为蓝色",
            "满 200 减 40，调用支付",
            "活动标题改成暑期档并开启短信推送",
            "删除所有数据",
            "库存 3.4 张",
            "库存 100 张，库存 200 张",
        ):
            with self.subTest(prompt=prompt), self.assertRaises(ValueError):
                self.apply(prompt)
        self.assertEqual(BASE["stock"], 100)

    def test_invalid_discount(self):
        with self.assertRaisesRegex(ValueError, "不能超过"):
            self.apply("满 30 减 60")

    def test_component_operations_and_scope(self):
        self.assertEqual(self.apply("隐藏商品推荐", "products")[0]["blocks"], ["hero", "coupon"])
        self.assertEqual(self.apply("依次展示商品区、主视觉、优惠券")[0]["blocks"], ["products", "hero", "coupon"])
        with self.assertRaisesRegex(ValueError, "其他组件"):
            self.apply("移除活动头图", "products")

    def test_noop(self):
        self.assertIn("无字段变化", self.apply("库存 100")[1])


class EvolutionTests(unittest.TestCase):
    def test_forks_are_bounded_and_isolated(self):
        strategy = initial_strategy()
        original = copy.deepcopy(strategy)
        promoted, report = evolve(strategy)
        self.assertEqual(strategy, original)
        self.assertEqual(sum(x["before"] for x in report["hiddenCases"]), report["before"])
        self.assertEqual(sum(x["after"] for x in report["hiddenCases"]), report["after"])
        self.assertTrue(promoted["recoverTimeout"])
        self.assertTrue(report["failures"])
        self.assertGreater(report["after"], report["before"])
        self.assertEqual(report["weightsAfter"], promoted["improver"]["weights"])
        counts = report["comparison"]
        self.assertLessEqual(len(counts["oldTrials"]), counts["budgetPerBranch"])
        self.assertLessEqual(len(counts["newTrials"]), counts["budgetPerBranch"])
        self.assertEqual(counts["calibrationTrials"], len(report["calibration"]))
        self.assertGreater(counts["newImprover"], counts["oldImprover"])

    def test_hidden_set_does_not_drive_promotions(self):
        hidden = _cases("hidden")
        with patch("server.agent_eval._cases", side_effect=lambda s: [] if s == "hidden" else _cases(s)):
            candidate, report = evolve(initial_strategy())
        normal, standard_report = evolve(initial_strategy())
        self.assertEqual(candidate, normal)
        self.assertEqual(report["total"], 0)
        self.assertEqual(standard_report["total"], len(hidden))

    def test_browser_observation_changes_ranking_input(self):
        _, baseline = evolve(initial_strategy())
        _, feedback = evolve(
            initial_strategy(), {"revision": 8, "status": "failed", "finding": "unreconciled_commit"}
        )
        self.assertEqual(
            feedback["rankingInputs"]["recoverTimeout"], baseline["rankingInputs"]["recoverTimeout"] + 1
        )
        self.assertTrue(any(case["id"] == "browser-8" for case in feedback["failures"]))

    def test_saturation_reports_no_further_gain(self):
        st = initial_strategy()
        for _ in range(2):
            st, _ = evolve(st)
        updated, report = evolve(st)
        self.assertEqual(st, updated)
        self.assertEqual(report["before"], report["after"])


class ModelTests(unittest.TestCase):
    def run_mock(self, answer, prompt="标题改为「春日」", scope="hero"):
        reply = {"choices": [{"message": {"content": json.dumps(answer)}}]}

        def send(request, timeout):
            self.assertEqual(request.full_url, "https://example.invalid/v1/chat/completions")
            self.assertEqual(request.get_header("Authorization"), "Bearer test-key")
            self.assertEqual(json.loads(request.data)["model"], "mock-model")
            self.assertEqual(timeout, 30)
            return io.BytesIO(json.dumps(reply).encode())

        env = {
            "CAMPAIGN_AGENT_BACKEND": "openai",
            "CAMPAIGN_OPENAI_MODEL": "mock-model",
            "CAMPAIGN_OPENAI_API_KEY": "test-key",
            "CAMPAIGN_OPENAI_BASE_URL": "https://example.invalid/v1",
        }
        with patch.dict(os.environ, env, clear=True), patch(
            "server.agent_engine.urlopen", side_effect=send
        ):
            return plan(BASE, prompt, scope, initial_strategy())

    def test_model_selects_patch(self):
        cfg, _ = self.run_mock({"status": "ok", "patch": {"title": "春日"}})
        self.assertEqual(cfg, {**BASE, "title": "春日"})

    def test_model_output_enforces_scope(self):
        with self.assertRaises(ValueError):
            self.run_mock({"status": "ok", "patch": {"title": "春日", "stock": 600}})

    def test_model_unknown_or_invalid_results_rejected(self):
        for reply in (
            {"status": "unsupported"},
            {"status": "ok", "patch": {"stock": True}},
            {"status": "ok", "patch": {"mystery": 1}},
            {"status": "ok", "patch": {"threshold": -4}},
        ):
            with self.assertRaises(ValueError):
                self.run_mock(reply, scope=None)

    def test_offline_path_makes_no_network_call(self):
        with patch.dict(os.environ, {}, clear=True), patch(
            "server.agent_engine.urlopen", side_effect=AssertionError("unexpected network")
        ):
            cfg, _ = plan(BASE, "限量 30 张", None, initial_strategy())
        self.assertEqual(cfg["stock"], 30)


if __name__ == "__main__":
    unittest.main()
