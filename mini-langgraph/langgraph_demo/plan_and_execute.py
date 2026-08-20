"""
LangGraph Plan-and-Execute 最小可运行 Demo
==========================================

这个脚本演示「智能体拿到任务后如何规划」的经典套路:
    任务 -> Planner(规划) -> Executor(执行一步) -> Replan(重新规划) -> ...直到完成

为了让你不用 API key 也能立刻跑起来,默认使用「模拟 LLM(mock)」。
当你设置了环境变量 OPENAI_API_KEY(可选 OPENAI_BASE_URL / MODEL_NAME)后,
脚本会自动切换为「真实大模型」来做规划。

运行:
    python plan_and_execute.py                 # 用默认任务
    python plan_and_execute.py "你的任务描述"     # 自定义任务
"""

import os
import operator
import warnings
from typing import List, Tuple, Annotated, TypedDict

# LangChain/LangGraph 在导入时会强制打印一些与本 demo 无关的弃用提示,
# 连 filterwarnings / PYTHONWARNINGS 都压不住,所以这里直接把告警的「显示」
# 环节置空,保持教学输出干净。(学习时如想看到所有警告,删掉下面一行即可。)
warnings.showwarning = lambda *args, **kwargs: None

from langgraph.graph import StateGraph, START, END  # noqa: E402


# ---------------------------------------------------------------------------
# 1. 定义「状态」(State)
#    这是在各个节点之间流动的共享数据。LangGraph 的核心就是「状态在图里流转」。
# ---------------------------------------------------------------------------
class PlanExecuteState(TypedDict):
    task: str                                        # 原始任务
    plan: List[str]                                  # 待执行的步骤列表
    # past_steps 用 Annotated + operator.add,表示每个节点返回的列表会被「追加合并」
    past_steps: Annotated[List[Tuple[str, str]], operator.add]
    response: str                                    # 最终答复(有值代表任务结束)


# ===========================================================================
# 2. 两种「大脑」:MockBrain(模拟) 和 RealBrain(真实 LLM)
#    它们提供相同的三个方法,所以图的结构完全不用改,只是换个大脑。
# ===========================================================================
class MockBrain:
    """不联网、不需要 key 的模拟大脑,用来清晰展示规划循环的骨架。"""

    def make_plan(self, task: str) -> List[str]:
        # 真实 LLM 会真正理解 task 再拆解;这里用固定套路模拟「拆解」动作。
        return [
            f"理解并分析任务:{task}",
            "收集/检索完成任务所需的信息",
            "基于信息执行核心操作",
            "汇总结果并给出最终答复",
        ]

    def execute(self, step: str, task: str) -> str:
        # 真实 Executor 会调用工具(搜索/读文件/执行代码)。这里返回模拟结果。
        return f"(模拟)已完成「{step}」,得到了阶段性结果。"

    def replan(self, state: PlanExecuteState) -> dict:
        # 重新规划:把已完成的第一步去掉;如果都做完了就产出最终答复。
        remaining = state["plan"][1:]
        if not remaining:
            done = " / ".join(s for s, _ in state["past_steps"])
            return {"response": f"任务「{state['task']}」已完成。经历的步骤:{done}"}
        return {"plan": remaining}


class RealBrain:
    """接真实大模型(OpenAI 兼容接口)的大脑,展示真正的 LLM 规划。"""

    def __init__(self):
        from langchain_openai import ChatOpenAI
        from pydantic import BaseModel, Field

        model = os.getenv("MODEL_NAME", "gpt-4o-mini")
        self.llm = ChatOpenAI(model=model, temperature=0)

        # 用「结构化输出」逼模型按我们要的格式返回,规划才稳定可用。
        class Plan(BaseModel):
            """把任务拆解成有序、可独立执行的步骤。"""
            steps: List[str] = Field(description="按顺序排列的步骤列表")

        class FinalOrReplan(BaseModel):
            """要么给出最终答复,要么给出剩余还需执行的步骤。"""
            response: str = Field(default="", description="若任务已完成则填最终答复,否则留空")
            steps: List[str] = Field(default_factory=list, description="若未完成则填剩余步骤")

        self._Plan = Plan
        self._FinalOrReplan = FinalOrReplan

    def make_plan(self, task: str) -> List[str]:
        planner = self.llm.with_structured_output(self._Plan)
        prompt = (
            "你是一个任务规划器。请把下面的任务拆解成有序、彼此独立、可逐条执行的步骤,"
            "不要包含多余解释。\n任务:" + task
        )
        result = planner.invoke(prompt)
        return result.steps

    def execute(self, step: str, task: str) -> str:
        prompt = (
            f"总任务是:{task}\n请执行其中这一具体步骤并给出结果:{step}"
        )
        return self.llm.invoke(prompt).content

    def replan(self, state: PlanExecuteState) -> dict:
        replanner = self.llm.with_structured_output(self._FinalOrReplan)
        history = "\n".join(f"- {s} => {r}" for s, r in state["past_steps"])
        prompt = (
            f"总任务:{state['task']}\n"
            f"原计划:{state['plan']}\n"
            f"已完成的步骤及结果:\n{history}\n\n"
            "如果任务已经可以给出最终答复,请在 response 写出答复、steps 留空;"
            "否则请在 steps 给出「还需执行」的剩余步骤、response 留空。"
        )
        result = replanner.invoke(prompt)
        if result.response:
            return {"response": result.response}
        return {"plan": result.steps}


def build_brain():
    """根据有没有 API key,自动决定用真实大模型还是模拟大脑。"""
    if os.getenv("OPENAI_API_KEY"):
        print("[brain] 检测到 OPENAI_API_KEY,使用『真实大模型』规划。\n")
        return RealBrain()
    print("[brain] 未检测到 OPENAI_API_KEY,使用『模拟大脑(mock)』。\n")
    return MockBrain()


# ===========================================================================
# 3. 用 LangGraph 把三个节点连成一张图
# ===========================================================================
def build_graph(brain):
    def plan_node(state: PlanExecuteState) -> dict:
        plan = brain.make_plan(state["task"])
        print("[Planner] 生成计划:")
        for i, s in enumerate(plan, 1):
            print(f"   {i}. {s}")
        return {"plan": plan}

    def execute_node(state: PlanExecuteState) -> dict:
        step = state["plan"][0]              # 永远执行当前计划的第一步
        result = brain.execute(step, state["task"])
        print(f"[Executor] 执行:{step}\n           -> {result}")
        return {"past_steps": [(step, result)]}

    def replan_node(state: PlanExecuteState) -> dict:
        out = brain.replan(state)
        if out.get("response"):
            print("[Replan] 判断:任务已完成。")
        else:
            print(f"[Replan] 判断:还需继续,剩余 {len(out['plan'])} 步。")
        return out

    # 条件边:replan 之后,有最终答复就结束,否则回到 executor 继续循环。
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
# 4. 入口
# ===========================================================================
def main():
    import sys

    task = sys.argv[1] if len(sys.argv) > 1 else "帮我规划一个周末去杭州的两天一夜旅行行程"

    print("=" * 60)
    print(f"任务: {task}")
    print("=" * 60)

    brain = build_brain()
    app = build_graph(brain)

    # recursion_limit 防止万一循环停不下来时无限跑。
    final_state = app.invoke(
        {"task": task, "plan": [], "past_steps": [], "response": ""},
        config={"recursion_limit": 50},
    )

    print("\n" + "=" * 60)
    print("最终答复:")
    print(final_state["response"])
    print("=" * 60)


if __name__ == "__main__":
    main()
