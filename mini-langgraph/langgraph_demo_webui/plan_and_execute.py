"""
LangGraph Plan-and-Execute Demo —— 第三版(可视化 + Web UI)的命令行入口
=======================================================================

这一版在「真实联网搜索版」基础上增加了两样东西:
  1. 流程图可视化:`python export_graph.py` 导出 Mermaid / PNG;
  2. Web UI:`streamlit run app.py` 在网页里输入任务、实时看每一步。

命令行用法和上一版完全一致(逻辑已抽到 agent_core.py 复用):
    export OPENAI_API_KEY="你的key"
    python plan_and_execute.py
    python plan_and_execute.py "查询2024年欧洲杯冠军是谁,并算出决赛的比分差"
    # 开启接地模式(强制只根据搜索结果回答、搜不到就说无法确认):
    GROUNDED=1 python plan_and_execute.py "查询2024年欧洲杯冠军是谁,并算出决赛的比分差"

搜索工具已换成 ddgs 多后端自动降级,可绕过代理环境下的
`Unsupported protocol version 0x304` 报错。
"""

import sys

from agent_core import build_app, run_stream


def main():
    task = sys.argv[1] if len(sys.argv) > 1 else "2024年欧洲杯冠军是谁?决赛对阵双方和最终比分是多少?"

    print("=" * 60)
    print(f"任务: {task}")
    print("=" * 60)

    # 有 key 用真实大模型+联网搜索;没 key 自动退回「模拟大脑」预览(见 agent_core)。
    app = build_app(emit=print)
    final_response = run_stream(app, task, emit=print)

    print("\n" + "=" * 60)
    print("最终答复:")
    print(final_response)
    print("=" * 60)


if __name__ == "__main__":
    main()
