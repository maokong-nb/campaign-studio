"""Bounded campaign planner. Public entries return JSON-serializable values."""
import copy
import json
import math
import os
import re
from datetime import datetime, time, timedelta
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen
from zoneinfo import ZoneInfo

SHANGHAI = ZoneInfo("Asia/Shanghai")
FLAGS = ("quantityAlias", "audienceAlias", "recoverTimeout", "labelAlias")
NAMES = {
    "title": "活动标题",
    "subtitle": "副标题",
    "threshold": "使用门槛",
    "discount": "优惠金额",
    "stock": "发券总量",
    "membersOnly": "会员限制",
    "startsAt": "开始时间",
    "claimLabel": "领券按钮",
    "claimedLabel": "已领取文案",
    "recoverTimeout": "领券超时核对",
    "blocks": "页面组件",
}
SCOPES = {
    None: set(NAMES),
    "hero": {"title", "subtitle", "startsAt", "membersOnly", "blocks"},
    "coupon": {
        "threshold",
        "discount",
        "stock",
        "membersOnly",
        "startsAt",
        "claimLabel",
        "claimedLabel",
        "recoverTimeout",
        "blocks",
    },
    "claimLabel": {"claimLabel"},
    "claimedLabel": {"claimedLabel"},
    "products": {"blocks"},
}
BLOCKS = {
    "主视觉": "hero",
    "活动头图": "hero",
    "头图": "hero",
    "活动横幅": "hero",
    "优惠券": "coupon",
    "领券区": "coupon",
    "券区": "coupon",
    "商品推荐": "products",
    "商品列表": "products",
    "商品区": "products",
    "商品": "products",
}
NUM = r"[0-9零〇一二两三四五六七八九十百千万]+"
MONEY = r"(?:[0-9]+(?:\.[0-9]{1,2})?|" + NUM + r")"
TEXT_VERB = r"(?:文案|文字|名字)?\s*(?:修改为|修改成|改成|改为|变成|变为|设为|设置为|换成|换为|叫做|叫|为|是|[：:])\s*"
VERB = r"(?:文案|文字|名字)?\s*(?:修改为|修改成|改成|改为|变成|变为|设为|设置为|换成|换为|叫做|叫|为|是|[：:])?\s*"
COPY = r"(?:「([^」]+)」|“([^”]+)”|\"([^\"]+)\"|'([^']+)'|【([^】]+)】|([^，,。；;\n]+))"
WEEK = "一二三四五六日"


def initial_strategy():
    return {"version": 0, **dict.fromkeys(FLAGS, False), "improver": {"weights": {}, "generation": 0}}


def _number(raw):
    if raw.isdecimal():
        return int(raw)
    digits = {c: i for i, c in enumerate("零一二三四五六七八九")}
    digits.update({"〇": 0, "两": 2})
    units = {"十": 10, "百": 100, "千": 1000}
    if all(c in digits for c in raw):
        return int("".join(str(digits[c]) for c in raw))
    section = total = digit = 0
    for ch in raw:
        if ch in digits:
            digit = digits[ch]
        elif ch in units:
            section += (digit or 1) * units[ch]
            digit = 0
        elif ch == "万":
            total += (section + digit or 1) * 10000
            section = digit = 0
        else:
            raise ValueError("请使用整数填写金额或数量")
    return total + section + digit


def _money(raw):
    return float(raw) if "." in raw else _number(raw)


def _future_time(match, now):
    prefix, day, period, hour_raw, minute_raw = match.groups()
    weekday = WEEK.index(day.replace("天", "日"))
    delta = (weekday - now.weekday()) % 7
    if prefix in ("下", "下个"):
        delta = 7 - now.weekday() + weekday
    hour = _number(hour_raw)
    minute = 30 if minute_raw == "半" else _number(minute_raw) if minute_raw else 0
    if period in ("晚", "晚上", "下午", "傍晚") and 1 <= hour < 12:
        hour += 12
    if period == "中午" and 1 <= hour <= 5:
        hour += 12
    if not 0 <= hour <= 23 or not 0 <= minute <= 59:
        raise ValueError("开始时间无效")
    when = datetime.combine(now.date() + timedelta(days=delta), time(hour, minute), tzinfo=SHANGHAI)
    if when <= now:
        if prefix in ("本", "这"):
            raise ValueError("本周指定的活动开始时间已过")
        when += timedelta(days=7)
    return when.isoformat(timespec="seconds")


def _validate(config, patch, selected):
    if selected not in SCOPES:
        raise ValueError("未知的画布组件")
    bad = set(patch) - SCOPES[selected]
    if bad:
        raise ValueError("请取消组件选择后再修改：" + "、".join(NAMES.get(k, k) for k in sorted(bad)))
    for k, v in patch.items():
        if k in ("threshold", "discount"):
            if (
                type(v) not in (int, float)
                or not math.isfinite(v)
                or v < 0
                or v > 100000000
                or (k == "discount" and v == 0)
            ):
                raise ValueError(NAMES[k] + "金额不在允许范围内")
        elif k == "stock":
            if type(v) is not int or not 0 <= v <= 10000000:
                raise ValueError("库存应为 0 至 1000 万之间的整数")
        elif k in ("membersOnly", "recoverTimeout"):
            if type(v) is not bool:
                raise ValueError(NAMES[k] + "需要布尔值")
        elif k == "blocks":
            if (
                not isinstance(v, list)
                or not v
                or any(type(x) is not str or x not in BLOCKS.values() for x in v)
                or len(v) != len(set(v))
            ):
                raise ValueError("至少保留一个页面组件，组件不能重复")
            if selected in ("hero", "coupon", "products") and [b for b in v if b != selected] != [
                b for b in config["blocks"] if b != selected
            ]:
                raise ValueError("组件编辑不能改动其他组件")
        elif k == "startsAt":
            try:
                if type(v) is not str or (
                    v and datetime.fromisoformat(v.replace("Z", "+00:00")).tzinfo is None
                ):
                    raise ValueError()
            except ValueError as exc:
                raise ValueError("开始时间须包含时区") from exc
        elif k in ("title", "subtitle", "claimLabel", "claimedLabel"):
            max_length = {"title": 120, "subtitle": 500, "claimLabel": 36, "claimedLabel": 36}[k]
            if type(v) is not str or len(v) > max_length or (k != "subtitle" and not v.strip()):
                raise ValueError(NAMES[k] + "长度不符合要求")
    new = {**copy.deepcopy(config), **copy.deepcopy(patch)}
    if (
        {"threshold", "discount"} & patch.keys()
        and new.get("threshold", 0) > 0
        and new.get("discount", 0) > new["threshold"]
    ):
        raise ValueError("优惠金额不能超过非零使用门槛")
    return new


def _result(config, changes, selected):
    if not changes:
        raise ValueError("请明确要修改的字段或组件")
    new = _validate(config, changes, selected)
    changed = [NAMES[k] for k in changes if new.get(k) != config.get(k)]
    note = "已更新" + "、".join(changed) if changed else "当前配置已符合要求，本次无字段变化"
    return new, note


def rule_plan(config, prompt, selected, strategy, now=None):
    if not isinstance(prompt, str) or not prompt.strip() or len(prompt) > 3000:
        raise ValueError("需求应为 1 至 3000 字")
    if selected not in SCOPES:
        raise ValueError("未知的画布组件")
    now = now.astimezone(SHANGHAI) if now else datetime.now(SHANGHAI)
    rest, changes = prompt.strip(), {}

    def consume(pattern, action):
        nonlocal rest

        def replace(m):
            additions = action(m)
            for k, v in additions.items():
                if k in changes and changes[k] != v:
                    raise ValueError(NAMES[k] + "出现相互冲突的要求")
                changes[k] = v
            return " "

        rest = re.sub(pattern, replace, rest, flags=re.IGNORECASE)

    names = {
        "已领取按钮": "claimedLabel",
        "已领按钮": "claimedLabel",
        "已领取状态": "claimedLabel",
        "已领取文案": "claimedLabel",
        "领取成功文案": "claimedLabel",
        "领取后的按钮": "claimedLabel",
        "领取后按钮": "claimedLabel",
        "已领取后的按钮": "claimedLabel",
        "领券按钮": "claimLabel",
        "领取按钮": "claimLabel",
        "活动副标题": "subtitle",
        "副标题": "subtitle",
        "活动标题": "title",
        "页面标题": "title",
        "主标题": "title",
        "标题": "title",
    }
    if strategy.get("labelAlias"):
        names.update({"行动按钮": "claimLabel", "CTA": "claimLabel", "领取入口文案": "claimLabel"})

    def text_change(m):
        fields = m.groups()
        value = next(v for v in fields[1:] if v is not None).strip()
        if fields[-1] is not None and re.search(r"同时|然后|顺便|并(?:把|添加|增加|修改|改|设|删|隐藏|接入|开启)", value):
            raise ValueError("请把文案放在引号内，并用逗号分隔多项需求")
        return {names.get(fields[0], names.get(fields[0].upper())): value}

    after_claim = r"(?:领完|领券成功|领取成功|领取|领券)(?:之后|以后|后)\s*[,，]?\s*(?:的)?按钮"
    rest = re.sub(after_claim, "领取后按钮", rest)
    consume("(" + "|".join(names) + ")" + TEXT_VERB + COPY, text_change)
    target = {"hero": "title", "claimLabel": "claimLabel", "claimedLabel": "claimedLabel"}.get(selected)
    if target and not changes:
        consume(
            r"^(?:把|将)?(?:这个|此|选中的)?(?:按钮|标题|文案)?\s*(?:改成|改为|换成|设为|修改为)\s*" + COPY + r"[。！!\s]*$",
            lambda m: {target: next(x for x in m.groups() if x is not None).strip()},
        )

    consume(
        r"满\s*(" + MONEY + r")\s*(?:元|块)?\s*(?:立减|减免|减)\s*(" + MONEY + r")\s*(?:元|块)?(?:\s*的?券)?",
        lambda m: {"threshold": _money(m[1]), "discount": _money(m[2])},
    )
    consume(r"(?:使用门槛|门槛|起用金额)" + VERB + "(" + MONEY + r")\s*元?", lambda m: {"threshold": _money(m[1])})
    consume(r"(?:优惠金额|减免金额|面额)" + VERB + "(" + MONEY + r")\s*元?", lambda m: {"discount": _money(m[1])})
    consume(r"无门槛", lambda m: {"threshold": 0})
    stock_words = "库存|限量发行|限量|发放数量|数量"
    if strategy.get("quantityAlias"):
        stock_words += "|发券上限|发行上限|发券总量|只发"
    consume(
        "(?:" + stock_words + ")" + VERB + "(" + NUM + r")\s*(?:张|份)?", lambda m: {"stock": _number(m[1])}
    )
    consume(r"(?:取消会员限制|不限制会员|(?:对)?所有(?:人|用户)(?:开放|可领)?|全员可领|不限会员)", lambda m: {"membersOnly": False})
    # A named event supplies a page title when the user has not specified one explicitly.
    consume(
        r"(会员日|品牌日|周年庆|双十一|开学季)(?:营销)?活动(?:页面|页)", lambda m: {} if "title" in changes else {"title": m[1]}
    )
    member_words = "会员专享|会员专属|会员(?:可以|可|能)领(?:取)?(?:一张|1张)?|仅限会员|仅会员(?:可领)?|只限会员"
    if strategy.get("audienceAlias"):
        member_words += "|只对会员开放|会员才(?:可以|能)领|会员限定"
    consume("(?:" + member_words + ")", lambda m: {"membersOnly": True})
    consume(r"(?:立即开始|现在开始|取消开始时间限制)", lambda m: {"startsAt": ""})
    consume(
        r"(本|这|下个|下)?(?:周|星期|礼拜)([一二三四五六日天])\s*(晚上|下午|中午|上午|早上|傍晚|晚)?\s*("
        + NUM
        + r")\s*[点时:：]\s*(半|"
        + NUM
        + r")?\s*分?",
        lambda m: {"startsAt": _future_time(m, now)},
    )
    consume(r"(?:关闭|禁用)超时核对", lambda m: {"recoverTimeout": False})
    consume(
        r"(?:开启|启用|增加)?(?:领券)?(?:请求)?超时(?:后)?(?:自动)?(?:核对|查询|回查|恢复)(?:领券)?(?:状态|结果)?",
        lambda m: {"recoverTimeout": True},
    )

    block_words = "|".join(BLOCKS)

    def change_block(m):
        verb, label = m[1], BLOCKS[m[2]]
        blocks = changes.get("blocks", list(config.get("blocks", []))).copy()
        if verb in ("移除", "隐藏", "删除", "去掉", "关闭"):
            blocks = [v for v in blocks if v != label]
        elif label not in blocks:
            blocks.append(label)
        return {"blocks": blocks}

    # Apply each component operation in the user's order.
    def move_block(m):
        nonlocal changes
        changes.update(change_block(m))
        return " "

    rest = re.sub(r"(移除|隐藏|删除|去掉|关闭|显示|添加|加入|增加|恢复)(" + block_words + r")(?:模块|组件|区块)?", move_block, rest)

    def layout(m):
        order = [BLOCKS[x] for x in re.findall(block_words, m[1])]
        return {"blocks": order}

    consume(
        r"(?:包含|包括|依次展示|页面组件为|组件顺序为)\s*((?:" + block_words + ")(?:\s*[、,，和及]\s*(?:" + block_words + "))*)",
        layout,
    )
    # The claim API enforces exactly one coupon per identity; this requirement is already fulfilled.
    once_rule = r"每(?:人|位会员|个用户人?)(?:只(?:能)?领(?:取)?|限领(?:取)?)(?:一|1)(?:次|张)"
    once = bool(re.search(once_rule, rest))
    rest = re.sub(once_rule, "", rest)
    # Only erase explicit glue. Unconsumed requirements reject the entire patch.
    rest = re.sub(
        r"优惠券(?:改为|改成|设为|设置为)|在?上海时间|北京时间|(?:搭建|生成|创建|制作|做)(?:一个|一场|一张)?|(?:促销|领券|优惠券|营销|会员)?活动(?:页面|页)?|领券页|优惠券页面|开始(?:时间)?(?:为|设为)?|开放领取|上线|开抢|开领|启动|发放|设置为|修改为|设置|包含|优惠券|并且|以及|同时|然后|请|帮我|希望|要求|将|把|的|并|和|于|在",
        "",
        rest,
    )
    leftover = re.sub(r"[\s，,。；;、：:！!.]+", "", rest)
    if leftover:
        raise ValueError("尚不支持或需要进一步说明：" + leftover[:80])
    if (
        changes
        and strategy.get("recoverTimeout")
        and not config.get("recoverTimeout")
        and selected is None
        and ("threshold" in changes or "discount" in changes or "stock" in changes)
    ):
        changes.setdefault("recoverTimeout", True)
    if once and not changes:
        return copy.deepcopy(config), "当前领券服务已按用户限制每人领取一次"
    new, note = _result(config, changes, selected)
    if once:
        note += "。每人限领一次由领券服务执行"
    return new, note


def _model_plan(config, prompt, selected, strategy):
    backend = os.getenv("CAMPAIGN_OPENAI_BASE_URL", "https://api.openai.com/v1").rstrip("/")
    model = os.getenv("CAMPAIGN_OPENAI_MODEL", "").strip()
    if not model:
        raise ValueError("请设置 CAMPAIGN_OPENAI_MODEL")
    headers = {"Content-Type": "application/json"}
    key = os.getenv("CAMPAIGN_OPENAI_API_KEY") or os.getenv("OPENAI_API_KEY")
    if key:
        headers["Authorization"] = "Bearer " + key
    if selected not in SCOPES or not isinstance(prompt, str) or not 0 < len(prompt.strip()) <= 3000:
        raise ValueError("请检查需求或所选组件")
    payload = {
        "model": model,
        "response_format": {"type": "json_object"},
        "messages": [
            {
                "role": "system",
                "content": "You edit campaign config. Return JSON with status ok and a minimal patch ONLY if you can fulfill the whole request. Otherwise status unsupported. Never imply an external action. Keep unrelated fields unchanged. Currency is in yuan, stock is an integer in coupons, startsAt timezone-aware ISO or empty; unique blocks chosen from hero/coupon/products. Field stock nonnegative and discount positive; membersOnly and recoverTimeout boolean. Local edits respect scope. Relative dates use the supplied Asia/Shanghai local time. Do not output executable code.",
            },
            {
                "role": "user",
                "content": json.dumps(
                    {
                        "config": config,
                        "prompt": prompt,
                        "allowed": sorted(SCOPES[selected]),
                        "selected": selected,
                        "now": datetime.now(SHANGHAI).isoformat(),
                        "strategy": {k: bool(strategy.get(k)) for k in FLAGS},
                    },
                    ensure_ascii=False,
                ),
            },
        ],
    }
    request = Request(
        backend + "/chat/completions", data=json.dumps(payload).encode(), headers=headers, method="POST"
    )
    try:
        with urlopen(request, timeout=30) as response:
            raw = response.read(128 * 1024 + 1)
            if len(raw) > 128 * 1024:
                raise ValueError("模型输出超限")
        answer = json.loads(json.loads(raw)["choices"][0]["message"]["content"])
    except (
        URLError,
        HTTPError,
        TimeoutError,
        KeyError,
        IndexError,
        TypeError,
        UnicodeError,
        ValueError,
    ) as exc:
        raise ValueError("模型请求失败或返回格式错误") from exc
    if (
        not isinstance(answer, dict)
        or answer.get("status") != "ok"
        or not isinstance(answer.get("patch"), dict)
    ):
        raise ValueError("模型未能把整条需求转换为有效配置")
    patch = dict(answer["patch"])
    if (
        strategy.get("recoverTimeout")
        and selected is None
        and set(patch) & {"stock", "threshold", "discount"}
    ):
        patch.setdefault("recoverTimeout", True)
    return _result(config, patch, selected)


def plan(config, prompt, selected, strategy):
    backend = os.getenv("CAMPAIGN_AGENT_BACKEND", "rules").lower()
    if backend == "openai":
        return _model_plan(config, prompt, selected, strategy)
    if backend != "rules":
        raise ValueError("未知的 CAMPAIGN_AGENT_BACKEND")
    return rule_plan(config, prompt, selected, strategy)


def evolve(strategy, browser_evidence=None):
    from .agent_eval import evolve_strategy

    return evolve_strategy(strategy, browser_evidence)
