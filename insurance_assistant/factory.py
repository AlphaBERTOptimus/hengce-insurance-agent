"""Build AgentScope models and the answer agent."""

from __future__ import annotations

from .config import Settings
from .paths import repo_root
from .prompts import ANSWER_SYSTEM
from .toolbox import product_insight, screen_products_tool, search_process_kb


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
    # 9 意图工具组：product_research 同时带筛选与详情两个工具，
    # sales_support / insurance_trust / global_refusal 是骨架问答、不挂工具。
    def _group(name, description, tools, skill_folders):
        return ToolGroup(
            name=name,
            description=description,
            instructions=f"只在{description}时调用对应工具，数字必须来自工具。",
            tools=tools,
            skills_or_loaders=[str(repo_root() / "skills" / folder) for folder in skill_folders],
        )

    groups = [
        _group(
            "insurance_product_research",
            "保险·产品研究",
            [
                FunctionTool(screen_products_tool, name="screen_products", is_read_only=True, permission=allow),
                FunctionTool(product_insight, is_read_only=True, permission=allow),
            ],
            ["product_screen", "product_insight"],
        ),
        _group(
            "insurance_business_process",
            "保险·业务流程",
            [FunctionTool(search_process_kb, is_read_only=True, permission=allow)],
            ["sales_process"],
        ),
    ]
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
