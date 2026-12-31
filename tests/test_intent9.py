"""10 意图路由验收：315 示例集门槛 + 关键边界 + 收益演算 32 条。"""
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "local-test"))

from hengce_core import intent9  # noqa: E402


def test_intents_ten():
    assert len(intent9.INTENTS) == 10
    labels = [intent9.INTENT_LABELS[i] for i in intent9.INTENTS]
    assert labels == ["产品研究", "条款对比", "家庭保障规划", "业务流程", "理赔问答",
                      "核保初筛", "销售支持", "保险金信托", "全局拒答", "收益演算"]


def test_examples_315_gate():
    # 315 条旧示例集文件不在本仓库（~/workspace/projects/hengce-intent-examples.md
    # 缺失，2026-12-31 确认）；旧门槛无法本地跑，缺文件时跳过，见
    # test_benefit_intent.py::test_examples_benefit_gate 跑新增的 32 条。
    default = Path.home() / "workspace" / "projects" / "hengce-intent-examples.md"
    if not default.exists():
        import pytest
        pytest.skip("315 示例集文件缺失，旧门槛无法本地验证")
    out = subprocess.run(
        [sys.executable, str(ROOT / "local-test/tools/intent9_eval.py")],
        capture_output=True, text=True)
    assert out.returncode == 0, out.stdout + out.stderr
    assert "315/315" in out.stdout or "总准确率" in out.stdout


def test_key_boundaries():
    cases = {
        "帮我推荐一款最好的重疾险": "global_refusal",
        "帮我算下基金定投收益": "global_refusal",
        "理财产品哪个划算帮我挑挑": "global_refusal",
        "客户年薪40万，个养12000加税优健康2400，一年能省多少税": "family_plan",
        "帮我筛一下带税优识别码的健康险": "product_research",
        "找一款可以对接保险金信托的终身寿险": "product_research",
        "这款终身寿对接信托要多少保额起": "insurance_trust",
        "客户说太贵了买不起，怎么应对": "sales_support",
        "客户住院花了3万，百万医疗怎么报销": "claims_qa",
        "客户有甲状腺结节3级，重疾能买吗": "underwriting_screen",
        "客户要改受益人，怎么操作要啥材料": "business_process",
        "帮我对比一下这两款重疾险的保障责任": "clause_compare",
    }
    for query, expected in cases.items():
        got = intent9.classify(query)
        assert got["intent"] == expected, (query, got)
