"""
LangGraph Plan-and-Execute Demo —— 真实联网搜索版
=================================================

和上一版(mock)相比,这一版是「真·智能体」:

    任务 -> Planner(真实大模型拆解) 
         -> Executor(带【真实网页搜索】工具的 ReAct 子agent,逐步执行)
         -> Replan(真实大模型重新规划) -> ...直到完成

也就是说,执行每一步时,智能体会**真的去联网搜索**,再根据搜到的内容继续。

本版还演示了「流式输出(streaming)」,分两层:
  - 外层:用 app.stream 边跑边出,每个节点一完成就实时显示,而非跑完才一次性打印;
  - 内层:Executor 用 子agent.stream 实时展示 ReAct 循环(想->搜->看->再想)。

需要两样东西:
  1. 一个大模型(用于规划和推理)—— 设置 OPENAI_API_KEY(可选 OPENAI_BASE_URL / MODEL_NAME)
  2. 一个搜索工具:
       - 默认用 ddgs(免费、无需 key),内部多后端自动降级,绕过
         `Unsupported protocol version 0x304` 这类代理/TLS 报错
       - 若设置了 TAVILY_API_KEY,则自动改用更稳定的 Tavily

「接地/溯源」开关(重点):
  - 普通模式(默认):模型可以结合自身知识回答,可能"凭记忆答对"而非真的搜到。
  - 接地模式(GROUNDED=1):强制只能依据搜索结果回答、要标 [来源n],搜不到就明说
    "搜索结果不足,无法确认"。用来验证答案到底是『搜出来的』还是『模型编的』。

运行:
    export OPENAI_API_KEY="你的key"
    python plan_and_execute.py
    python plan_and_execute.py "查询2024年欧洲杯冠军是谁,并算出决赛的比分差"
    # 开启接地模式(强制只根据搜索结果回答):
    GROUNDED=1 python plan_and_execute.py "查询2024年欧洲杯冠军是谁,并算出决赛的比分差"
"""

import os
import operator
import warnings
from typing import List, Tuple, Annotated, TypedDict

# LangChain/LangGraph 导入时会强制打印一些无关的弃用提示,这里直接接管告警显示,
# 保持教学输出干净。(想看到所有警告就删掉下面这行)
warnings.showwarning = lambda *args, **kwargs: None

from langgraph.graph import StateGraph, START, END  # noqa: E402
from langgraph.prebuilt import create_react_agent  # noqa: E402


# ---------------------------------------------------------------------------
# 1. 状态(State):在各节点间流动的共享数据
# ---------------------------------------------------------------------------
class PlanExecuteState(TypedDict):
    task: str
    plan: List[str]
    past_steps: Annotated[List[Tuple[str, str]], operator.add]
    response: str


# ---------------------------------------------------------------------------
# 2. 真实的「网页搜索工具」
#    优先用 Tavily(需 key,更稳),否则用 ddgs(免费无 key)。
#
#    为什么不直接用 langchain_community 的 DuckDuckGoSearchResults?
#    因为在有代理/TLS 拦截的网络里,它(和 ddgs 的 duckduckgo 后端)会报
#    `ValueError: Unsupported protocol version 0x304`。经实测,ddgs 的
#    brave / bing / yahoo 等后端能正常返回,所以这里自己包一个
#    「多后端自动降级」的工具:一个后端失败就自动换下一个,直到搜到为止。
# ---------------------------------------------------------------------------

# 按优先级排列的搜索后端;前面的失败(报错/空结果/摘要全空)就自动降级到后面的。
# 顺序是实测挑的:yahoo 摘要最全(接地最有用),brave 常常只有标题没摘要故靠后。
SEARCH_BACKENDS = ["yahoo", "bing", "duckduckgo", "brave", "google", "mojeek"]


def build_search_tool():
    if os.getenv("TAVILY_API_KEY"):
        from langchain_tavily import TavilySearch
        print("[tool] 使用 Tavily 搜索(联网,需 key,最稳)。")
        return TavilySearch(max_results=4)

    from ddgs import DDGS
    from langchain_core.tools import tool

    print(f"[tool] 使用 ddgs 多后端搜索(联网,免费无需 key);后端优先级={SEARCH_BACKENDS}")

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
# 3. 大模型 + 结构化输出(用于规划)
# ---------------------------------------------------------------------------
def build_llm():
    if not os.getenv("OPENAI_API_KEY"):
        raise SystemExit(
            "\n[需要大模型] 这一版要真正联网+推理,必须有一个大模型。\n"
            "请先设置环境变量后再运行,例如:\n"
            '    export OPENAI_API_KEY="你的key"\n'
            "  (用第三方 OpenAI 兼容服务再加: export OPENAI_BASE_URL=\"https://.../v1\")\n"
            "  (可选指定模型:     export MODEL_NAME=\"gpt-4o-mini\")\n"
        )
    from langchain_openai import ChatOpenAI
    model = os.getenv("MODEL_NAME", "gpt-4o-mini")
    # 显式读取自定义服务地址(兼容 OPENAI_BASE_URL / OPENAI_API_BASE 两种写法),
    # 并明确传给 ChatOpenAI,避免"以为设了却没生效、请求跑去 OpenAI 官方"的坑。
    base_url = os.getenv("OPENAI_BASE_URL") or os.getenv("OPENAI_API_BASE")
    print(f"[llm] 模型={model}  base_url={base_url or 'https://api.openai.com/v1(默认)'}")
    kwargs = {"model": model, "temperature": 0}
    if base_url:
        kwargs["base_url"] = base_url
    return ChatOpenAI(**kwargs)


# ---------------------------------------------------------------------------
# 2.5 「接地/溯源」开关(grounding):强制模型只能根据搜索结果回答
#     用法:GROUNDED=1 python plan_and_execute.py "..."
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


from pydantic import BaseModel, Field  # noqa: E402


class Plan(BaseModel):
    """把任务拆解成有序、可独立执行的步骤。"""
    steps: List[str] = Field(description="按顺序排列的步骤列表")


class FinalOrReplan(BaseModel):
    """要么给出最终答复,要么给出剩余还需执行的步骤。"""
    response: str = Field(default="", description="若任务已完成则填最终答复,否则留空")
    steps: List[str] = Field(default_factory=list, description="若未完成则填剩余步骤")


# ===========================================================================
# 4. 用 LangGraph 组装:Planner -> Executor(ReAct+搜索) -> Replan -> 循环
# ===========================================================================
def build_graph(llm, executor_agent):
    # 结构化输出用 method="json_mode",兼容性最好:
    #   - 默认 json_schema:DeepSeek 报 "This response_format type is unavailable now"
    #   - function_calling:会强制 tool_choice,DeepSeek 思考模型报 "Thinking mode does
    #     not support this tool_choice"
    #   - json_mode:只用 response_format={"type":"json_object"},DeepSeek 支持;
    #     但要求我们在 prompt 里【明确说明想要的 JSON 结构】,且提示里要出现 "json" 字样。
    planner = llm.with_structured_output(Plan, method="json_mode")
    replanner = llm.with_structured_output(FinalOrReplan, method="json_mode")

    def plan_node(state: PlanExecuteState) -> dict:
        prompt = (
            "你是任务规划器。把下面的任务拆解成有序、彼此独立、可逐条执行的步骤,"
            "每步尽量是一个可通过『联网搜索 + 推理』完成的小目标。\n"
            "只输出 json,格式为 {\"steps\": [\"步骤1\", \"步骤2\", ...]},不要多余解释。\n"
            "任务:" + state["task"]
        )
        plan = planner.invoke(prompt).steps
        print("[Planner] 生成计划:")
        for i, s in enumerate(plan, 1):
            print(f"   {i}. {s}")
        return {"plan": plan}

    def execute_node(state: PlanExecuteState) -> dict:
        step = state["plan"][0]
        print(f"\n[Executor] 正在执行(可联网搜索):{step}")
        # 把当前步骤交给带搜索工具的 ReAct 子agent,它会自行决定要不要搜、搜什么。
        agent_input = {
            "messages": [
                ("user",
                 f"总任务:{state['task']}\n"
                 f"请完成其中这一步,必要时使用搜索工具查证:{step}\n"
                 f"给出这一步的简洁结论。")
            ]
        }
        # 【流式·内层】不用 .invoke 一次性拿结果,而是用 .stream 实时观察
        # ReAct 子agent 的内部循环:想 -> 调搜索工具 -> 看结果 -> 再想。
        # stream_mode="updates":每当某个内部节点(agent/tools)产出新内容就吐一块。
        answer = ""
        for chunk in executor_agent.stream(agent_input, stream_mode="updates"):
            for node_out in chunk.values():
                for msg in node_out.get("messages", []):
                    tool_calls = getattr(msg, "tool_calls", None)
                    if tool_calls:
                        for tc in tool_calls:
                            query = tc.get("args", {}).get("query", tc.get("args"))
                            print(f"   ↳ 🔍 调用搜索:{query}")
                    elif getattr(msg, "type", None) == "tool":
                        snippet = str(msg.content).replace("\n", " ")[:160]
                        print(f"   ↳ 📄 搜索返回:{snippet}…")
                    elif getattr(msg, "type", None) == "ai" and msg.content:
                        # 子agent 的阶段性/最终推理。最后一条没有工具调用的 ai 消息即结论。
                        answer = msg.content
                        print(f"   ↳ 🤖 模型思考:{answer[:160]}{'…' if len(answer) > 160 else ''}")
        return {"past_steps": [(step, answer)]}

    def replan_node(state: PlanExecuteState) -> dict:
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
            print("\n[Replan] 判断:任务已完成。")
            return {"response": out.response}
        print(f"\n[Replan] 判断:还需继续,剩余 {len(out.steps)} 步。")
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
# 5. 入口
# ===========================================================================
def main():
    import sys

    task = sys.argv[1] if len(sys.argv) > 1 else "2024年欧洲杯冠军是谁?决赛对阵双方和最终比分是多少?"

    print("=" * 60)
    print(f"任务: {task}")
    print("=" * 60)

    llm = build_llm()                              # 没有 key 会在这里友好退出
    search_tool = build_search_tool()

    # 【开关】接地模式:强制只根据搜索结果回答(GROUNDED=1 开启)。
    grounded = grounded_enabled()
    system_prompt = SYSTEM_GROUNDED if grounded else SYSTEM_NORMAL
    print(
        f"[mode] {'🔒 接地模式(GROUNDED):只能依据搜索结果回答,搜不到就说无法确认' if grounded else '🔓 普通模式:允许结合模型自身知识(设 GROUNDED=1 可开启接地模式)'}"
    )

    # create_react_agent:LangGraph 自带的「会用工具的智能体」,
    # 它内部就是 ReAct 循环(想 -> 调工具 -> 看结果 -> 再想)。
    # prompt=... 就是给这个子agent 的系统提示,接地模式的严格规则从这里生效。
    executor_agent = create_react_agent(llm, [search_tool], prompt=system_prompt)

    app = build_graph(llm, executor_agent)

    # 【流式·外层】不用 app.invoke(跑完才返回),而是用 app.stream 边跑边出:
    # stream_mode="updates" 会在 planner / executor / replan 每个节点【一完成】
    # 就立刻把它的输出吐出来,于是你能实时看到整个规划循环推进的过程。
    # (节点内部已经各自 print 了细节,这里只负责驱动循环并捕获最终答复。)
    final_response = ""
    for chunk in app.stream(
        {"task": task, "plan": [], "past_steps": [], "response": ""},
        stream_mode="updates",
        config={"recursion_limit": 50},
    ):
        for node_out in chunk.values():
            if isinstance(node_out, dict) and node_out.get("response"):
                final_response = node_out["response"]

    print("\n" + "=" * 60)
    print("最终答复:")
    print(final_response)
    print("=" * 60)


if __name__ == "__main__":
    main()
