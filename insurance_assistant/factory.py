"""Build AgentScope models and the answer agent."""

from __future__ import annotations

from .config import Settings
from .paths import skills_dir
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
    root = skills_dir()
    toolkit = Toolkit(
        tool_groups=[
            ToolGroup(
                name="product_insight",
                description="点名某款演示产品，或比较样本库里某类产品的整体水平时使用。",
                instructions="调用 product_insight。点名用 lookup，全库或某险种对比用 compare_market。",
                tools=[
                    FunctionTool(
                        product_insight,
                        is_read_only=True,
                        permission=allow,
                    )
                ],
                skills_or_loaders=[str(root / "product_insight")],
            ),
            ToolGroup(
                name="product_screen",
                description="用户给出保费、保额、年龄、等待期、豁免、保障期限等筛选或排序条件时使用。",
                instructions="调用 screen_products，把阈值写成数字。不要口头筛选。",
                tools=[
                    FunctionTool(
                        screen_products_tool,
                        name="screen_products",
                        is_read_only=True,
                        permission=allow,
                    )
                ],
                skills_or_loaders=[str(root / "product_screen")],
            ),
            ToolGroup(
                name="sales_process",
                description="投保、健康告知、犹豫期、理赔、双录、适当性或销售合规问题时使用。",
                instructions="调用 search_process_kb，回答必须写来源文件名。",
                tools=[
                    FunctionTool(
                        search_process_kb,
                        is_read_only=True,
                        permission=allow,
                    )
                ],
                skills_or_loaders=[str(root / "sales_process")],
            ),
        ]
    )
    state = AgentState()
    state.permission_context.mode = PermissionMode.BYPASS
    return Agent(
        name="衡策",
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
