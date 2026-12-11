"""Build AgentScope models and the answer agent."""

from __future__ import annotations

from .config import Settings
from .paths import repo_root
from .prompts import ANSWER_SYSTEM
from .domains.registry import skill_dir
from .toolbox import (
    fund_insight_tool,
    fund_process_tool,
    fund_screen_tool,
    product_insight,
    screen_products_tool,
    search_process_kb,
    wealth_insight_tool,
    wealth_process_tool,
    wealth_screen_tool,
)


def build_model(settings: Settings, *, temperature: float, max_tokens: int, stream: bool):
    from agentscope.credential import OpenAICredential
    from agentscope.model import OpenAIChatModel

    extra_body = None
    if settings.provider == "dashscope":
        extra_body = {"enable_thinking": False}
    return OpenAIChatModel(
        credential=OpenAICredential(
            api_key=settings.api_key,
            base_url=settings.base_url,
        ),
        model=settings.model,
        parameters=OpenAIChatModel.Parameters(
            temperature=temperature,
            max_tokens=max_tokens,
        ),
        stream=stream,
        client_kwargs={"timeout": 90},
        extra_body=extra_body,
    )


def build_answer_agent(settings: Settings):
    from agentscope.agent import Agent, InjectionConfig, ReActConfig
    from agentscope.permission import PermissionBehavior, PermissionDecision, PermissionMode
    from agentscope.state import AgentState
    from agentscope.tool import FunctionTool, ToolGroup, Toolkit

    allow = PermissionDecision(
        behavior=PermissionBehavior.ALLOW,
        message="演示只读工具，自动允许。",
    )
    specs = [
        ("insurance_product_insight", "保险·产品洞见", product_insight, None, "insurance", "product_insight"),
        ("insurance_product_screen", "保险·产品筛选", screen_products_tool, "screen_products", "insurance", "product_screen"),
        ("insurance_sales_process", "保险·业务流程", search_process_kb, None, "insurance", "sales_process"),
        ("fund_product_insight", "基金·产品洞见", fund_insight_tool, "fund_insight", "fund", "product_insight"),
        ("fund_product_screen", "基金·产品筛选", fund_screen_tool, "fund_screen", "fund", "product_screen"),
        ("fund_sales_process", "基金·业务流程", fund_process_tool, "fund_process", "fund", "sales_process"),
        ("wealth_product_insight", "理财·产品洞见", wealth_insight_tool, "wealth_insight", "wealth", "product_insight"),
        ("wealth_product_screen", "理财·产品筛选", wealth_screen_tool, "wealth_screen", "wealth", "product_screen"),
        ("wealth_sales_process", "理财·业务流程", wealth_process_tool, "wealth_process", "wealth", "sales_process"),
    ]
    groups = []
    for name, description, func, tool_name, domain, intent in specs:
        tool = FunctionTool(func, name=tool_name, is_read_only=True, permission=allow) if tool_name else FunctionTool(func, is_read_only=True, permission=allow)
        groups.append(
            ToolGroup(
                name=name,
                description=description,
                instructions=f"只在{description}时调用对应工具，数字必须来自工具。",
                tools=[tool],
                skills_or_loaders=[skill_dir(domain, intent)],
            )
        )
    from .toolbox import plan_family_tool

    family_root = repo_root() / "skills" / "family"
    groups.append(
        ToolGroup(
            name="insurance_family_plan",
            description="家庭保障规划。保额和保费只能引用规则引擎，不能心算或改写。",
            instructions="依次使用画像、缺口、匹配、合规和报告技能。不要改数字。",
            tools=[
                FunctionTool(
                    plan_family_tool,
                    name="plan_family",
                    is_read_only=True,
                    permission=allow,
                )
            ],
            skills_or_loaders=[
                str(family_root / name)
                for name in ("profile", "gap", "match", "report", "compliance")
            ],
        )
    )
    toolkit = Toolkit(tool_groups=groups)
    state = AgentState()
    state.permission_context.mode = PermissionMode.BYPASS
    return Agent(
        name="知全",
        system_prompt=ANSWER_SYSTEM,
        model=build_model(
            settings,
            temperature=settings.answer_temperature,
            max_tokens=1800,
            stream=True,
        ),
        toolkit=toolkit,
        state=state,
        react_config=ReActConfig(max_iters=8),
        injection_config=InjectionConfig(timezone="Asia/Shanghai"),
    )
