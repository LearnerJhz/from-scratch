"""
Web UI(Streamlit):把命令行 demo 变成能演示给别人看的小产品
==============================================================

在网页里:
  - 左侧填大模型 key / 模型名(也可在终端先 export 好,这里就不用填)
  - 中间输入任务,点「开始」
  - 实时看到 Planner / Executor(联网搜索)/ Replan 一步步的过程,最后给出答复
  - 顶部还画出了这个 agent 的执行流程图(Mermaid)

运行:
    streamlit run app.py
"""

import os

import streamlit as st
import streamlit.components.v1 as components

from agent_core import build_app, run_stream, export_mermaid, has_api_key


st.set_page_config(page_title="LangGraph 规划智能体", page_icon="🧭", layout="centered")
st.title("🧭 LangGraph Plan-and-Execute 智能体")
st.caption("规划 → 执行(真实联网搜索)→ 重新规划,循环到完成。过程实时可见。")


def render_mermaid(code: str, height: int = 280):
    """用 mermaid.js(CDN)在网页里把流程图画出来。"""
    html = f"""
    <div class="mermaid">{code}</div>
    <script type="module">
      import mermaid from 'https://cdn.jsdelivr.net/npm/mermaid@10/dist/mermaid.esm.min.mjs';
      mermaid.initialize({{ startOnLoad: true, theme: 'neutral' }});
    </script>
    """
    components.html(html, height=height)


with st.expander("📈 这个 agent 的执行流程图", expanded=True):
    render_mermaid(export_mermaid())


# ---- 侧边栏:配置大模型(也可改用终端环境变量) ----
with st.sidebar:
    st.header("⚙️ 模型配置")
    st.caption("若已在终端 export 过这些变量,留空即可。")
    api_key = st.text_input("OPENAI_API_KEY", type="password", value="")
    base_url = st.text_input("OPENAI_BASE_URL(第三方兼容服务才填)", value="")
    model_name = st.text_input("MODEL_NAME", value=os.getenv("MODEL_NAME", "gpt-4o-mini"))
    tavily_key = st.text_input("TAVILY_API_KEY(可选,更稳的搜索)", type="password", value="")

    st.divider()
    grounded = st.checkbox(
        "🔒 接地模式(只根据搜索结果回答)",
        value=os.getenv("GROUNDED", "0").lower() not in ("0", "", "false", "no"),
        help="开启后强制模型必须先搜、只能用搜索结果、给结论标 [来源n],搜不到就明说"
             "『搜索结果不足,无法确认』。用来验证答案到底是搜出来的还是模型编的。",
    )


def apply_env():
    if api_key:
        os.environ["OPENAI_API_KEY"] = api_key
    if base_url:
        os.environ["OPENAI_BASE_URL"] = base_url
    if model_name:
        os.environ["MODEL_NAME"] = model_name
    if tavily_key:
        os.environ["TAVILY_API_KEY"] = tavily_key
    # 勾选框直接决定 GROUNDED,每次点「开始」都同步一次(可开可关)。
    os.environ["GROUNDED"] = "1" if grounded else "0"


task = st.text_input(
    "你的任务",
    value="2024年欧洲杯冠军是谁?决赛对阵双方和最终比分是多少?",
)

run = st.button("🚀 开始", type="primary")

if run:
    apply_env()

    if not has_api_key():
        st.info("未检测到 key —— 现在以『模拟模式(mock)』预览:流程/流式都是真的,内容是模拟的、不联网。"
                "填入左侧 OPENAI_API_KEY 即可切换为真实大模型 + 联网搜索。")

    st.subheader("实时过程")
    log_box = st.empty()
    log_lines: list[str] = []

    def emit(msg: str):
        # 每来一条就刷新一次占位区,从而在网页上「边跑边出」。
        log_lines.append(str(msg).rstrip("\n"))
        log_box.code("\n".join(log_lines), language=None)

    try:
        with st.spinner("智能体工作中(规划 / 联网搜索 / 推理)..."):
            app = build_app(emit=emit)              # 没 key 会抛 RuntimeError
            final_response = run_stream(app, task, emit=emit)
    except RuntimeError as e:
        st.error(str(e))
        st.stop()
    except Exception as e:  # 搜索限流、网络等运行期问题,友好提示
        st.error(f"运行出错:{e}")
        st.stop()

    st.subheader("✅ 最终答复")
    st.success(final_response or "(未产出最终答复)")
