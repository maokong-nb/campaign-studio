"""Offline strategy evolution and paired evaluation. Run python -m server.agent_eval."""
import argparse
import copy
import json
from dataclasses import dataclass, field
from datetime import datetime

from .agent_engine import FLAGS, SHANGHAI, initial_strategy, rule_plan

NOW = datetime(2026, 11, 18, 12, tzinfo=SHANGHAI)
BASE = {
    "title": "会员周末",
    "subtitle": "限时领券",
    "threshold": 200,
    "discount": 30,
    "stock": 100,
    "membersOnly": False,
    "startsAt": "",
    "claimLabel": "立即领取",
    "claimedLabel": "已领取",
    "recoverTimeout": False,
    "blocks": ["hero", "coupon", "products"],
}
DESCRIPTIONS = {
    "quantityAlias": "识别发券上限表达",
    "audienceAlias": "识别会员限定表达",
    "recoverTimeout": "提交超时后根据领取记录确认结果",
    "labelAlias": "识别行动按钮表达",
}
TRIES = 2


@dataclass(frozen=True)
class Case:
    name: str
    prompt: str
    expected: dict = field(default_factory=dict)
    selected: str = None
    committed: bool = None


def _cases(split):
    if split == "training":
        return [
            Case("t-stock-1", "发券上限 80 张", {"stock": 80}),
            Case("t-stock-2", "发行上限 380 张", {"stock": 380}),
            Case("t-stock-3", "只发 600 张", {"stock": 600}),
            Case("t-stock-4", "发券总量 700 张", {"stock": 700}),
            Case("t-button-1", "CTA 改成「马上领」", {"claimLabel": "马上领"}),
            Case("t-button-2", "行动按钮改为「领券」", {"claimLabel": "领券"}),
            Case("t-member-1", "会员限定", {"membersOnly": True}),
            Case("t-lost-ack", "满 300 减 50", {"discount": 50, "threshold": 300}, committed=True),
            Case("t-lost-no-commit", "库存 420 张", {"stock": 420}, committed=False),
            Case("t-base", "把标题改为「会员日」", {"title": "会员日"}),
        ]
    if split == "validation":
        return [
            Case("v-stock", "发券总量设置为 830 张", {"stock": 830}),
            Case("v-button", "领取入口文案改成「立即参与」", {"claimLabel": "立即参与"}),
            Case("v-member-a", "只对会员开放", {"membersOnly": True}),
            Case("v-member-b", "会员才可以领", {"membersOnly": True}),
            Case("v-lost-a", "库存 120 张", {"stock": 120}, committed=True),
            Case("v-lost-b", "满 90 减 20", {"discount": 20, "threshold": 90}, committed=False),
            Case(
                "v-lost-c",
                "满 100 减 15，库存 300",
                {"threshold": 100, "discount": 15, "stock": 300},
                committed=True,
            ),
            Case("v-preserve", "换成「抢先领取」", {"claimLabel": "抢先领取"}, "claimLabel"),
        ]
    if split == "adaptation":
        return [
            Case("a-stock-a", "只发八百张", {"stock": 800}),
            Case("a-stock-b", "发行上限一千张", {"stock": 1000}),
            Case("a-stock-c", "发券上限 450", {"stock": 450}),
            Case("a-member", "会员才能领", {"membersOnly": True}),
            Case("a-btn-a", "CTA设为「立即抢」", {"claimLabel": "立即抢"}),
            Case("a-btn-b", "行动按钮改为「去领取」", {"claimLabel": "去领取"}),
            Case("a-lost-a", "库存改成 680", {"stock": 680}, committed=True),
            Case("a-lost-b", "满 80 减 9", {"threshold": 80, "discount": 9}, committed=False),
        ]
    if split == "hidden":
        return [
            Case(
                "h-01", "设置满六百减七十，库存三百张", {"threshold": 600, "discount": 70, "stock": 300}, committed=True
            ),
            Case("h-02", "会员专享，限量五百张", {"membersOnly": True, "stock": 500}, committed=False),
            Case(
                "h-03",
                "满 899 减 99，周五晚八点开始",
                {"threshold": 899, "discount": 99, "startsAt": "2026-11-20T20:00:00+08:00"},
                committed=True,
            ),
            Case("h-04", "发券上限改为九百张，会员专享", {"stock": 900, "membersOnly": True}),
            Case("h-05", "只对会员开放，满一百减七", {"membersOnly": True, "discount": 7, "threshold": 100}),
            Case("h-06", "会员才可以领，库存 350", {"membersOnly": True, "stock": 350}),
            Case("h-07", "行动按钮设为「先领后购」，满 78 减 12", {"claimLabel": "先领后购", "threshold": 78, "discount": 12}),
            Case("h-08", "CTA改为「会员领好礼」", {"claimLabel": "会员领好礼"}, "claimLabel"),
            Case("h-09", "改为「已放入券包」", {"claimedLabel": "已放入券包"}, "claimedLabel"),
            Case("h-10", "活动标题改为「周五夜场」，限量 480 张", {"title": "周五夜场", "stock": 480}),
            Case("h-11", "移除商品推荐", {"blocks": ["hero", "coupon"]}),
            Case("h-12", "满 140 减 18", {"threshold": 140, "discount": 18}),
        ]
    raise ValueError("unknown split")


def _claim_outcome(config, committed):
    # Deterministic event replay: response lost, authoritative ledger read available.
    # The HTTP/DB implementation is independently covered by the integration tests.
    ledger = {"ticket-17"} if committed else set()
    if not config.get("recoverTimeout"):
        return "结果未知"
    return "已领取" if "ticket-17" in ledger else "可重试"


def evaluate(strategy, cases):
    rows = []
    for case in cases:
        try:
            cfg, _ = rule_plan(BASE, case.prompt, case.selected, strategy, now=NOW)
            diff = {
                k: {"expected": v, "actual": cfg.get(k)}
                for k, v in case.expected.items()
                if cfg.get(k) != v
            }
            # Enforce field preservation; globally generated coupon configs may inherit recovery.
            allowed = set(case.expected)
            if not case.selected and any(k in case.expected for k in ("threshold", "discount", "stock")):
                allowed.add("recoverTimeout")
            for k, v in BASE.items():
                if k not in allowed and cfg.get(k) != v:
                    diff[k] = {"expected": v, "actual": cfg.get(k)}
            if case.committed is not None:
                actual = _claim_outcome(cfg, case.committed)
                expected = "已领取" if case.committed else "可重试"
                if actual != expected:
                    diff["超时核对"] = {"expected": expected, "actual": actual}
            error = json.dumps(diff, ensure_ascii=False) if diff else ""
        except ValueError as exc:
            error = str(exc)
        rows.append({"id": case.name, "prompt": case.prompt, "passed": not error, "observation": error})
    return rows


def _score(rows):
    return sum(row["passed"] for row in rows)


def _proposal_counts(rows):
    cues = {
        "quantityAlias": ("发券总量", "发券上限", "发行上限", "只发"),
        "audienceAlias": ("会员限定", "只对会员开放", "会员才"),
        "labelAlias": ("CTA", "行动按钮", "领取入口"),
        "recoverTimeout": ("超时核对",),
    }
    return {
        flag: sum(
            not row["passed"]
            and any(cue in row["observation"] or cue in row["prompt"] for cue in cues[flag])
            for row in rows
        )
        for flag in FLAGS
    }


def _rank(rows, weights, strategy):
    counts = _proposal_counts(rows)
    return sorted(
        (flag for flag in FLAGS if counts[flag] and not strategy.get(flag)),
        key=lambda flag: -counts[flag] * weights.get(flag, 1),
    )


def _trials(base, proposals, validation, limit):
    best = copy.deepcopy(base)
    base_rows = evaluate(base, validation)
    logs = []
    for flag in proposals[:limit]:
        child = dict(best, **{flag: True})
        rows = evaluate(child, validation)
        gain = _score(rows) - _score(base_rows)
        regressions = [p["id"] for p, q in zip(base_rows, rows) if p["passed"] and not q["passed"]]
        accepted = gain > 0 and not regressions
        logs.append({"candidate": flag, "gain": gain, "regressions": regressions, "accepted": accepted})
        if accepted:
            best, base_rows = child, rows
    return best, logs


def _learn_weights(base, training_rows, validation):
    # Estimate how well each observed training symptom predicts cross-case repair:
    # validation improvement / matching training errors, with Laplace smoothing.
    counts = _proposal_counts(training_rows)
    baseline = evaluate(base, validation)
    old_weights = base.get("improver", {}).get("weights", {})
    new_weights = dict(old_weights)
    log = []
    for flag in FLAGS:
        if base.get(flag) or not counts[flag]:
            continue
        outcome = evaluate(dict(base, **{flag: True}), validation)
        learned = (_score(outcome) - _score(baseline) + 1) / (counts[flag] + 1)
        new_weights[flag] = round(max(0, learned), 3)
        log.append(
            {
                "candidate": flag,
                "matchedFailures": counts[flag],
                "validationGain": _score(outcome) - _score(baseline),
                "weight": new_weights[flag],
            }
        )
    return new_weights, log


def _fork(base, weights, adaptation_rows, validation):
    proposals = _rank(adaptation_rows, weights, base)
    return _trials(base, proposals, validation, TRIES)


def evolve_strategy(strategy, browser_evidence=None):
    # All proposals, parameter learning, and promotion are complete before hidden is loaded.
    base = copy.deepcopy(strategy)
    train, valid, adapt = map(_cases, ("training", "validation", "adaptation"))
    failures = evaluate(base, train)
    weights, calibration = _learn_weights(base, failures, valid)
    prior = base.get("improver", {})
    adaptation_rows = evaluate(base, adapt)
    browser_rows = []
    if (
        browser_evidence
        and browser_evidence.get("status") == "failed"
        and browser_evidence.get("finding") == "unreconciled_commit"
    ):
        browser_rows.append(
            {
                "id": "browser-" + str(browser_evidence.get("revision", "unknown")),
                "prompt": "浏览器注入领券回包丢失",
                "passed": False,
                "observation": "超时核对失败：服务端发券已成功，页面未确认结果",
            }
        )
    adaptation_rows.extend(browser_rows)
    old, old_log = _fork(base, prior.get("weights", {}), adaptation_rows, adapt)
    child, new_log = _fork(base, weights, adaptation_rows, adapt)
    changed = child != base or weights != prior.get("weights", {})
    child["version"] = base.get("version", 0) + int(changed)
    child["improver"] = {
        "weights": weights,
        "generation": prior.get("generation", 0) + int(weights != prior.get("weights", {})),
    }
    hidden = _cases("hidden")
    before_rows, after_rows, old_rows = [evaluate(s, hidden) for s in (base, child, old)]
    failrows = [row for row in failures if not row["passed"]]
    accepted = [DESCRIPTIONS[x["candidate"]] for x in new_log if x["accepted"]]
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
            {"title": "调整候选优先级", "detail": f"逐个试验 {len(calibration)} 个有界候选，按验证集净收益与开发集故障数更新排序权重。"},
            {
                "title": "晋升并离线验收",
                "detail": ("、".join(accepted) if accepted else "本轮无新策略晋升")
                + "。"
                + f"隐藏集 {_score(before_rows)}/{len(hidden)} → {_score(after_rows)}/{len(hidden)}。",
            },
        ],
        "failures": failrows + browser_rows,
        "rankingInputs": _proposal_counts(adaptation_rows),
        "calibration": calibration,
        "weightsBefore": prior.get("weights", {}),
        "weightsAfter": weights,
        "comparison": {
            "baseline": _score(before_rows),
            "oldImprover": _score(old_rows),
            "newImprover": _score(after_rows),
            "total": len(hidden),
            "oldTrials": old_log,
            "newTrials": new_log,
            "budgetPerBranch": TRIES,
            "calibrationTrials": len(calibration),
            "protocol": "同一初始生成策略，各最多验证两个候选；校准候选的额外成本单列。确定性规则与模拟领券回执，不调用模型。",
        },
        "hiddenCases": [
            {"id": a["id"], "before": b["passed"], "after": a["passed"]}
            for b, a in zip(before_rows, after_rows)
        ],
    }
    return child, report


def main():
    parser = argparse.ArgumentParser(description="运行确定性生成策略与二阶分叉实验")
    parser.add_argument("--rounds", type=int, default=1, choices=range(1, 9))
    args = parser.parse_args()
    strategy = initial_strategy()
    results = []
    for _ in range(args.rounds):
        strategy, report = evolve_strategy(strategy)
        results.append(report)
    print(json.dumps({"strategy": strategy, "reports": results}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
