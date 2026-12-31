"""收益演算意图（2026-12-31 规格）验收：32 条示例路由 + 缺参反问 + 无数据口径。

规格：~/workspace/side-chats/02a86885-fdc8-47ca-8591-e31078f0e309/shared/知全-收益演算意图新增规格与示例-2026-12-31.md
示例集：local-test/tools/benefit_calc_examples.md（32 条）。
315 条旧示例集文件不在本仓库，见 test_intent9.py::test_examples_315_gate 的 skip 说明；
本文件只断言能本地验证的部分：32 条路由全过 + 缺参/无数据行为。
"""
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "local-test"))

from hengce_core import benefit as benmod  # noqa: E402
from hengce_core import intent9  # noqa: E402

# (问句, 期望意图, 期望 kind, 是否须反问)
CASES = [
    ("这款增额寿第10年现金价值多少", "benefit_calc", "single", True),
    ("交5年每年10万，第8年退保能拿多少", "benefit_calc", "single", True),
    ("这款年金60岁开始每年领多少", "benefit_calc", "single", True),
    ("回本是第几年", "benefit_calc", "single", True),
    ("内部收益率是多少", "benefit_calc", "single", True),
    ("趸交一万现金价值怎么变", "benefit_calc", "single", True),
    ("35岁女交3年每年5万，增额寿第15年多少钱", "benefit_calc", "single", True),
    ("这款产品退保金表给我", "benefit_calc", "single", True),
    ("年金领取总额能超过保费吗", "benefit_calc", "single", True),
    ("第几年现金价值超过已交保费", "benefit_calc", "single", True),
    ("这两款增额寿哪款第20年现金价值高", "clause_compare", None, False),
    ("这款重疾险保什么", "product_research", None, False),
    ("我家年收入30万保额缺口多少", "family_plan", None, False),
    ("A和B条款除外责任有什么不同", "clause_compare", None, False),
    ("交10年每年2万年金，65岁领多少", "benefit_calc", "single", True),
    ("保证领取和分红部分分开算", "benefit_calc", "single", True),
    ("万能账户按保证利率第10年多少", "benefit_calc", "single", True),
    ("这款产品IRR算一下", "benefit_calc", "single", True),
    ("这款产品现金价值多少", "benefit_calc", "single", True),
    ("这款产品回本是第几年", "benefit_calc", "single", True),
    ("增额寿保额每年递增后第N年身故金多少", "benefit_calc", "single", True),
    ("退保损失最大是哪年", "benefit_calc", "single", True),
    ("年金保证领取20年总共多少", "benefit_calc", "single", True),
    ("交费期3年和5年现金价值差多少", "benefit_calc", "single", True),
    ("这款两全到期能拿多少", "benefit_calc", "single", True),
    ("孩子0岁交10年每年3万，18岁现金价值", "benefit_calc", "single", True),
    ("收益超3%的产品有哪些", "benefit_calc", "screen_neutral", False),
    ("这款产品说明书利益演示第20年多少", "benefit_calc", "single", True),
    ("保费豁免后现金价值还涨吗", "benefit_calc", "single", True),
    ("一次性交100万第5年能取多少", "benefit_calc", "single", True),
    ("年金和增额寿哪个回本快", "clause_compare", None, False),
    ("现金价值表按每1000元保额，我保额50万怎么换算", "benefit_calc", "unit_convert", True),
]


def test_examples_benefit_gate():
    """32 条示例集走 eval 脚本，全过才算通过（315+新增全集的本地可验部分）。"""
    out = subprocess.run(
        [sys.executable, str(ROOT / "local-test/tools/intent9_eval.py"),
         str(ROOT / "local-test/tools/benefit_calc_examples.md")],
        capture_output=True, text=True)
    assert out.returncode == 0, out.stdout + out.stderr
    assert "32/32" in out.stdout, out.stdout


def test_spec_32_routing():
    assert len(CASES) == 32
    for query, expected, kind, clarify in CASES:
        got = intent9.classify(query)
        assert got["intent"] == expected, (query, got)
        assert got.get("benefit_kind") == kind, (query, got)
        assert got["needs_clarification"] == clarify, (query, got)


def test_missing_params_name_what_is_missing():
    got = intent9.classify("这款产品现金价值多少")
    assert got["missing_params"] == ["年龄", "性别", "保费", "交费期"]
    assert "年龄" in got["clarifying_question"] and "产品" not in got["clarifying_question"]
    got = intent9.classify("35岁女交3年每年5万，增额寿第15年多少钱")
    assert got["missing_params"] == ["产品"]
    # 口径 B 后两款+对比语义先归条款对比；无对比语义的多款逐款问法
    # （如“分别是多少”）仍进收益演算对比框架，缺参反问两款产品名。
    got = intent9.classify("这两款增额寿的现金价值分别是多少")
    assert got["intent"] == "benefit_calc", got
    assert got.get("benefit_kind") == "compare_frame", got
    assert "两款产品名" in got["missing_params"]
    assert "这两款产品的全名" in got["clarifying_question"]


def test_params_complete_needs_no_clarification():
    got = intent9.classify("40岁男交10年每年58660，这款产品IRR算一下")
    assert got["intent"] == "benefit_calc"
    assert got["needs_clarification"] is False
    assert got["missing_params"] == []
    params = got["benefit_params"]
    assert (params["age"], params["gender"], params["premium"], params["pay_years"]) == (40, "男", 58660, 10)


def test_payout_age_is_not_entry_age():
    got = intent9.classify("这款年金60岁开始每年领多少")
    assert got["benefit_params"].get("payout_age") == 60
    assert "age" not in got["benefit_params"]
    assert "开始领取年龄" not in got["missing_params"]
    got = intent9.classify("交10年每年2万年金，65岁领多少")
    assert got["benefit_params"].get("payout_age") == 65


def test_no_data_product_says_so_plainly():
    # BN-001 无现金价值表：demo 返回 not_collected，服务端按规格口径直说算不了。
    res = benmod.demo(benmod.load(), "BN-001", 40, "男", 10)
    assert res["ok"] is False
    assert res["status"] == "not_collected"
    assert "不展示利益数字" in res["message"]


def test_params_complete_product_gives_numbers():
    # HC-F30-15（中意臻享一生倍享版）：40 岁男、10 年交、年交 58660，第 10 年有数。
    res = benmod.demo(benmod.load(), "HC-F30-15", 40, "男", 10)
    assert res["ok"] is True, res
    row10 = [r for r in res["rows"] if r["year"] == 10]
    assert len(row10) == 1 and row10[0]["cash_value"] > 0
    assert res["breakeven_year"] is not None


def test_guaranteed_and_nonguaranteed_are_separated():
    # 分红型 HC-F30-24：红利演示不展示，数字里不出现红利演示值。
    res = benmod.demo(benmod.load(), "HC-F30-24", 0, "男", 1)
    assert res["ok"] is False
    assert "红利演示不展示" in res["message"]
    assert "682.20" not in str(res) and "697.46" not in str(res)
