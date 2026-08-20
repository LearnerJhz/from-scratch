"""
共享核心:Plan-and-Execute 智能体的全部逻辑(可被 CLI / Web UI / 导图脚本复用)
=============================================================================

这是在 `langgraph_demo_realsearch` 基础上做的「第三版」的核心模块。
最关键的重构:把所有「打印」改成调用一个 `emit(...)` 回调,
于是同一套 agent 逻辑既能把过程打到【终端】(emit=print),
也能实时显示在【网页】上(emit=往 Streamlit 容器里写)。

对外主要提供:
    build_app(emit)        -> 组装好的 LangGraph 应用(可直接 .stream / .invoke)
    initial_state(task)    -> 构造初始状态
    run_stream(app, task, emit) -> 跑一遍并流式产出,返回最终答复
    export_mermaid()       -> 导出流程图的 Mermaid 文本(画图用,不需要 key)
"""

import os
import operator
import warnings
from typing import List, Tuple, Annotated, TypedDict, Callable

# LangChain/LangGraph 导入时会强制打印一些无关的弃用提示,这里直接接管告警显示,
# 保持输出干净。(想看到所有警告就删掉下面这行)
warnings.showwarning = lambda *args, **kwargs: None

from langgraph.graph import StateGraph, START, END  # noqa: E402
from langgraph.prebuilt import create_react_agent  # noqa: E402
from pydantic import BaseModel, Field  # noqa: E402


# ---------------------------------------------------------------------------
# 1. 状态(State):在各节点间流动的共享数据
# ---------------------------------------------------------------------------
class PlanExecuteState(TypedDict):
    task: str
    plan: List[str]
    past_steps: Annotated[List[Tuple[str, str]], operator.add]
    response: str


# ---------------------------------------------------------------------------
# 2. 结构化输出模型(让大模型按固定格式返回,规划才稳定可解析)
# ---------------------------------------------------------------------------
class Plan(BaseModel):
    """把任务拆解成有序、可独立执行的步骤。"""
    steps: List[str] = Field(description="按顺序排列的步骤列表")


class FinalOrReplan(BaseModel):
    """要么给出最终答复,要么给出剩余还需执行的步骤。"""
    response: str = Field(default="", description="若任务已完成则填最终答复,否则留空")
    steps: List[str] = Field(default_factory=list, description="若未完成则填剩余步骤")


# ---------------------------------------------------------------------------
# 3. 真实的「网页搜索工具」:优先 Tavily(需 key,更稳),否则用 ddgs(免费)
#
#    为什么不直接用 langchain_community 的 DuckDuckGoSearchResults?
#    因为在有代理/TLS 拦截的网络里,它(和 ddgs 的 duckduckgo 后端)会报
#    `ValueError: Unsupported protocol version 0x304`。经实测,ddgs 的
#    yahoo / bing / brave 等后端能正常返回,所以这里自己包一个
#    「多后端自动降级」的工具:一个后端失败(报错/空结果/摘要全空)就换下一个。
# ---------------------------------------------------------------------------

# 按优先级排列的搜索后端;前面的失败就自动降级到后面的。
# 顺序是实测挑的:yahoo 摘要最全(接地最有用),brave 常常只有标题没摘要故靠后。
SEARCH_BACKENDS = ["yahoo", "bing", "duckduckgo", "brave", "google", "mojeek"]


def build_search_tool(emit: Callable[[str], None] = print):
    if os.getenv("TAVILY_API_KEY"):
        from langchain_tavily import TavilySearch
        emit("[tool] 使用 Tavily 搜索(联网,需 key,最稳)。")
        return TavilySearch(max_results=4)

    from ddgs import DDGS
    from langchain_core.tools import tool

    emit(f"[tool] 使用 ddgs 多后端搜索(联网,免费无需 key);后端优先级={SEARCH_BACKENDS}")

    @tool
    def web_search(query: str) -> str:
        """联网搜索网页并返回若干条结果。
        输入:一个精准的查询词(尽量用具体、无歧义的关键词,例如带年份和赛事全称)。
        输出:编号的搜索结果,每条含标题、摘要和来源链接,可据此查证事实。"""
        errors = []
        for backend in SEARCH_BACKENDS:
            try:
                results = DDGS().text(query, max_results=4, backend=backend)
            except Exception as e:  # 该后端不可用(如 0x304),降级到下一个
                errors.append(f"{backend}: {type(e).__name__}: {str(e)[:50]}")
                continue
            if not results:
                errors.append(f"{backend}: 空结果")
                continue
            # 有些后端(如 brave)只返回标题、摘要全空,对"接地"没用,降级到下一个。
            if not any((r.get("body") or "").strip() for r in results):
                errors.append(f"{backend}: 摘要全空")
                continue
            lines = [f"(搜索后端: {backend})"]
            for i, r in enumerate(results, 1):
                title = (r.get("title") or "").strip()
                body = (r.get("body") or "").strip()
                href = (r.get("href") or "").strip()
                lines.append(f"[来源{i}] {title}\n{body}\n链接: {href}")
            return "\n\n".join(lines)
        return "【搜索失败:所有后端均无结果】\n" + " | ".join(errors)

    return web_search


# ---------------------------------------------------------------------------
# 3.5 「接地/溯源」开关(grounding):强制模型只能根据搜索结果回答
#     用法:GROUNDED=1 python plan_and_execute.py "..."(Web UI 里有勾选框)
#
#     作用:给 Executor 的 ReAct 子agent 注入一段严格的系统提示,规定它
#     只能依据 web_search 的返回来回答、必须先搜、每个结论要标 [来源n],
#     搜不到就必须说「搜索结果不足,无法确认」——从而验证答案到底是
#     『搜出来的』还是『模型凭记忆编的』。
# ---------------------------------------------------------------------------
def grounded_enabled() -> bool:
    return os.getenv("GROUNDED", "0").lower() not in ("0", "", "false", "no")


# 严格模式:只能用搜索结果,禁止先验知识。
SYSTEM_GROUNDED = (
    "你是一个【只依据证据】回答的研究助手。必须严格遵守:\n"
    "1. 回答任何事实性问题前,【必须】先调用 web_search 工具查证。\n"
    "2. 你【只能】使用 web_search 返回的搜索结果作为依据,"
    "【严禁】使用你自己的记忆、训练知识或任何猜测。\n"
    "3. 每一个关键结论后面,都要用 [来源n] 标注它出自哪一条搜索结果。\n"
    "4. 如果搜索结果里找不到能支撑答案的信息,必须直接回答:"
    "『搜索结果不足,无法确认』,并说明缺什么——绝不允许自行编造或脑补。\n"
    "5. 搜索词要精准、无歧义(带上年份、赛事/机构全称等)。"
)

# 普通模式:允许结合自身知识,鼓励但不强制搜索。
SYSTEM_NORMAL = (
    "你是一个善用工具的研究助手。遇到需要查证的事实,请调用 web_search 搜索后再回答,"
    "给出简洁准确的结论。"
)


# ---------------------------------------------------------------------------
# 4. 大模型(用于规划与推理)。没 key 会抛出清晰的错误。
# ---------------------------------------------------------------------------
def build_llm():
    if not os.getenv("OPENAI_API_KEY"):
        raise RuntimeError(
            "这一版要真正联网+推理,必须有一个大模型。\n"
            "请先设置环境变量 OPENAI_API_KEY 后再运行,例如:\n"
            '    export OPENAI_API_KEY="你的key"\n'
            '  (用第三方 OpenAI 兼容服务再加: export OPENAI_BASE_URL="https://.../v1")\n'
            '  (可选指定模型:     export MODEL_NAME="gpt-4o-mini")'
        )
    from langchain_openai import ChatOpenAI
    model = os.getenv("MODEL_NAME", "gpt-4o-mini")
    # 显式读取自定义服务地址(兼容 OPENAI_BASE_URL / OPENAI_API_BASE 两种写法),
    # 并明确传给 ChatOpenAI,避免"以为设了却没生效、请求跑去 OpenAI 官方"的坑。
    base_url = os.getenv("OPENAI_BASE_URL") or os.getenv("OPENAI_API_BASE")
    kwargs = {"model": model, "temperature": 0}
    if base_url:
        kwargs["base_url"] = base_url
    return ChatOpenAI(**kwargs)


# ===========================================================================
# 5. 组装 LangGraph 图:Planner -> Executor(ReAct+搜索) -> Replan -> 循环
#    所有过程输出都走 emit 回调,所以终端和网页可以共用同一套逻辑。
# ===========================================================================
def build_graph(llm, executor_agent, emit: Callable[[str], None] = print):
    def plan_node(state: PlanExecuteState) -> dict:
        # method="json_mode":兼容性最好(DeepSeek 思考模型不支持 json_schema,
        # 也不支持 function_calling 的强制 tool_choice)。json_mode 只用
        # response_format={"type":"json_object"},但要求 prompt 里说明 JSON 结构、含 "json" 字样。
        planner = llm.with_structured_output(Plan, method="json_mode")
        prompt = (
            "你是任务规划器。把下面的任务拆解成有序、彼此独立、可逐条执行的步骤,"
            "每步尽量是一个可通过『联网搜索 + 推理』完成的小目标。\n"
            "只输出 json,格式为 {\"steps\": [\"步骤1\", \"步骤2\", ...]},不要多余解释。\n"
            "任务:" + state["task"]
        )
        plan = planner.invoke(prompt).steps
        emit("[Planner] 生成计划:")
        for i, s in enumerate(plan, 1):
            emit(f"   {i}. {s}")
        return {"plan": plan}

    def execute_node(state: PlanExecuteState) -> dict:
        step = state["plan"][0]
        emit(f"\n[Executor] 正在执行(可联网搜索):{step}")
        agent_input = {
            "messages": [
                ("user",
                 f"总任务:{state['task']}\n"
                 f"请完成其中这一步,必要时使用搜索工具查证:{step}\n"
                 f"给出这一步的简洁结论。")
            ]
        }
        # 【流式·内层】用 .stream 实时观察 ReAct 子agent 的循环:
        # 想 -> 调搜索工具 -> 看结果 -> 再想。
        answer = ""
        for chunk in executor_agent.stream(agent_input, stream_mode="updates"):
            for node_out in chunk.values():
                for msg in node_out.get("messages", []):
                    tool_calls = getattr(msg, "tool_calls", None)
                    if tool_calls:
                        for tc in tool_calls:
                            query = tc.get("args", {}).get("query", tc.get("args"))
                            emit(f"   ↳ 🔍 调用搜索:{query}")
                    elif getattr(msg, "type", None) == "tool":
                        snippet = str(msg.content).replace("\n", " ")[:160]
                        emit(f"   ↳ 📄 搜索返回:{snippet}…")
                    elif getattr(msg, "type", None) == "ai" and msg.content:
                        answer = msg.content
                        emit(f"   ↳ 🤖 模型思考:{answer[:160]}{'…' if len(answer) > 160 else ''}")
        return {"past_steps": [(step, answer)]}

    def replan_node(state: PlanExecuteState) -> dict:
        replanner = llm.with_structured_output(FinalOrReplan, method="json_mode")
        history = "\n".join(f"- {s} => {r}" for s, r in state["past_steps"])
        grounded_note = (
            "【接地模式】最终答复只能依据上面『已完成步骤的结果』,不得加入其中没有的信息;"
            "若结果显示信息不足,response 就如实回答『搜索结果不足,无法确认』。\n"
            if grounded_enabled() else ""
        )
        prompt = (
            f"总任务:{state['task']}\n"
            f"原计划:{state['plan']}\n"
            f"已完成的步骤及结果:\n{history}\n\n"
            + grounded_note +
            "只输出 json,格式为 {\"response\": \"最终答复\", \"steps\": [\"剩余步骤\", ...]}。\n"
            "若已能给出最终答复:response 填答复、steps 填空数组 [];"
            "否则:response 填空字符串 \"\"、steps 填还需执行的剩余步骤。"
        )
        out = replanner.invoke(prompt)
        if out.response:
            emit("\n[Replan] 判断:任务已完成。")
            return {"response": out.response}
        emit(f"\n[Replan] 判断:还需继续,剩余 {len(out.steps)} 步。")
        return {"plan": out.steps}

    def should_continue(state: PlanExecuteState) -> str:
        return END if state.get("response") else "executor"

    graph = StateGraph(PlanExecuteState)
    graph.add_node("planner", plan_node)
    graph.add_node("executor", execute_node)
    graph.add_node("replan", replan_node)

    graph.add_edge(START, "planner")
    graph.add_edge("planner", "executor")
    graph.add_edge("executor", "replan")
    graph.add_conditional_edges("replan", should_continue, ["executor", END])

    return graph.compile()


# ===========================================================================
# 6. 便捷封装
# ===========================================================================
def build_mock_graph(emit: Callable[[str], None] = print):
    """无 key 预览用:用「模拟大脑」跑通整个规划循环(不联网、不调大模型)。

    流程骨架、状态流转、流式输出都是真的,只是「智能」部分是写死的固定套路,
    方便没有 key 时也能完整看一遍 Web UI / 命令行的运行效果。
    """
    def plan_node(state: PlanExecuteState) -> dict:
        task = state["task"]
        plan = [
            f"理解并分析任务:{task}",
            "收集/检索完成任务所需的信息",
            "基于信息执行核心操作",
            "汇总结果并给出最终答复",
        ]
        emit("[Planner] 生成计划:")
        for i, s in enumerate(plan, 1):
            emit(f"   {i}. {s}")
        return {"plan": plan}

    def execute_node(state: PlanExecuteState) -> dict:
        step = state["plan"][0]
        emit(f"\n[Executor] 正在执行(模拟):{step}")
        # 模拟 ReAct 子agent 的几步,让预览也有「边查边做」的样子。
        emit(f"   ↳ 🔍 调用搜索:{step}")
        emit("   ↳ 📄 搜索返回:(模拟)找到了若干相关资料…")
        answer = f"(模拟)已完成「{step}」,得到了阶段性结果。"
        emit(f"   ↳ 🤖 模型思考:{answer}")
        return {"past_steps": [(step, answer)]}

    def replan_node(state: PlanExecuteState) -> dict:
        remaining = state["plan"][1:]
        if not remaining:
            done = " / ".join(s for s, _ in state["past_steps"])
            emit("\n[Replan] 判断:任务已完成。")
            return {"response": f"(模拟)任务「{state['task']}」已完成。经历的步骤:{done}"}
        emit(f"\n[Replan] 判断:还需继续,剩余 {len(remaining)} 步。")
        return {"plan": remaining}

    def should_continue(state: PlanExecuteState) -> str:
        return END if state.get("response") else "executor"

    graph = StateGraph(PlanExecuteState)
    graph.add_node("planner", plan_node)
    graph.add_node("executor", execute_node)
    graph.add_node("replan", replan_node)
    graph.add_edge(START, "planner")
    graph.add_edge("planner", "executor")
    graph.add_edge("executor", "replan")
    graph.add_conditional_edges("replan", should_continue, ["executor", END])
    return graph.compile()


def has_api_key() -> bool:
    return bool(os.getenv("OPENAI_API_KEY"))


def build_app(emit: Callable[[str], None] = print):
    """构建应用:有 key 用真实大模型 + 联网搜索,没 key 自动退回「模拟大脑」预览。"""
    if not has_api_key():
        emit("[brain] 未检测到 OPENAI_API_KEY,使用『模拟大脑(mock)』预览,不联网、不调模型。")
        return build_mock_graph(emit)

    _model = os.getenv("MODEL_NAME", "gpt-4o-mini")
    _base = os.getenv("OPENAI_BASE_URL") or os.getenv("OPENAI_API_BASE") or "https://api.openai.com/v1(默认)"
    emit(f"[brain] 使用『真实大模型 + 联网搜索』。模型={_model}  base_url={_base}")
    llm = build_llm()
    search_tool = build_search_tool(emit)

    # 【开关】接地模式:强制只根据搜索结果回答(GROUNDED=1 或 Web UI 勾选开启)。
    grounded = grounded_enabled()
    system_prompt = SYSTEM_GROUNDED if grounded else SYSTEM_NORMAL
    emit(
        "[mode] 🔒 接地模式(GROUNDED):只能依据搜索结果回答,搜不到就说无法确认"
        if grounded else
        "[mode] 🔓 普通模式:允许结合模型自身知识(设 GROUNDED=1 可开启接地模式)"
    )

    # create_react_agent:LangGraph 自带的「会用工具的智能体」,内部就是 ReAct 循环。
    # prompt=... 就是给这个子agent 的系统提示,接地模式的严格规则从这里生效。
    executor_agent = create_react_agent(llm, [search_tool], prompt=system_prompt)
    return build_graph(llm, executor_agent, emit)


def initial_state(task: str) -> dict:
    return {"task": task, "plan": [], "past_steps": [], "response": ""}


def run_stream(app, task: str, emit: Callable[[str], None] = print) -> str:
    """【流式·外层】用 app.stream 边跑边出,返回最终答复。"""
    final_response = ""
    for chunk in app.stream(
        initial_state(task),
        stream_mode="updates",
        config={"recursion_limit": 50},
    ):
        for node_out in chunk.values():
            if isinstance(node_out, dict) and node_out.get("response"):
                final_response = node_out["response"]
    return final_response


# ===========================================================================
# 7. 导出流程图(Mermaid)——只看图结构,不需要 key、不联网
# ===========================================================================
def _structure_only_app():
    """仅用于画图:节点函数体不会被执行,所以传 None 当 llm/executor 即可。"""
    return build_graph(llm=None, executor_agent=None, emit=lambda *_: None)


def export_mermaid() -> str:
    """返回流程图的 Mermaid 文本。"""
    return _structure_only_app().get_graph().draw_mermaid()


def export_mermaid_png(path: str) -> bool:
    """尝试把流程图渲染成 PNG 存到 path(需要联网调用 mermaid.ink)。成功返回 True。"""
    try:
        png = _structure_only_app().get_graph().draw_mermaid_png()
        with open(path, "wb") as f:
            f.write(png)
        return True
    except Exception:
        return False
