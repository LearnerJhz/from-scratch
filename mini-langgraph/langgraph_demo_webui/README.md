# LangGraph 智能体 Demo —— 第三版(可视化 + Web UI)

这是前两版的进阶版:在「真实联网搜索 + 流式输出」的基础上,再加两样让 agent **「看得见」** 的能力:

1. **流程图可视化** —— 一行命令把这个 agent 的执行图导成 Mermaid / PNG;
2. **Web UI** —— 用 Streamlit 包一层,在网页里输入任务、**实时**看到每一步规划与联网搜索,从命令行脚本变成能演示给别人看的小产品。

底层依然是经典的 **Plan-and-Execute** 范式,逻辑和第二版一致,只是把代码重构成可复用的核心模块。

```
任务 ──▶ Planner(大模型拆解步骤)
      ──▶ Executor(带【真实网页搜索】的 ReAct 子agent,逐步执行)
      ──▶ Replan(大模型判断:完成?还是继续?)
            ▲                                  │
            └──────────── 没完成就回去 ◀────────┘
                          完成了 ──▶ 结束
```

---

## 一、和前两版的关系

| 版本 | 目录 | 特点 |
|---|---|---|
| 第一版 | `../langgraph_demo` | mock 大脑,零配置、不要 key,看懂规划循环骨架 |
| 第二版 | `../langgraph_demo_realsearch` | 真实大模型 + 真实联网搜索 + 流式输出 |
| **第三版(本目录)** | `langgraph_demo_webui` | 在第二版之上,**加流程图可视化 + Web UI** |

> 学习顺序建议:第一版看骨架 → 第二版看「真 agent + 流式」 → 第三版看「可视化 + 产品化」。

---

## 二、文件结构(重构说明)

为了让 **命令行 / 网页 / 导图脚本** 三者共用同一套 agent 逻辑,这一版把核心抽成了一个模块:

```
langgraph_demo_webui/
├── agent_core.py         # ★核心:状态/工具/大模型/图,全部过程输出走 emit 回调
├── plan_and_execute.py   # 命令行入口(emit=print)
├── export_graph.py       # 导出流程图:生成 graph.mmd / graph.png
├── app.py                # Streamlit Web UI(emit=往网页实时写)
├── requirements.txt
└── README.md
```

**关键重构:`emit` 回调。** 第二版里到处是 `print(...)`,只能打到终端。这一版把它们换成
`emit(...)` 回调:命令行传 `emit=print`,网页传一个「往 Streamlit 容器里写」的函数。
**同一套 agent 逻辑,输出既能进终端、也能进网页**——这就是为什么能轻松加 Web UI。

---

## 三、安装

```bash
cd /Users/bytedance/person/design/langgraph_demo_webui
python3 -m venv .venv
source .venv/bin/activate            # Windows: .venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements.txt
```

---

## 四、功能 1:把 agent 的执行图「画出来」

```bash
python export_graph.py
```

这一步 **不需要 key、只看图结构**,会:

- 生成 `graph.mmd`(Mermaid 文本,可贴进任意 Markdown);
- 在终端打印同样的 Mermaid;
- 尝试生成 `graph.png`(需联网,内部走 mermaid.ink 渲染;失败也不影响前两项)。

导出的流程图(已贴在下面):

```mermaid
graph TD;
	__start__([__start__]):::first
	planner(planner)
	executor(executor)
	replan(replan)
	__end__([__end__]):::last
	__start__ --> planner;
	planner --> executor;
	executor --> replan;
	replan -.-> executor;
	replan -.-> __end__;
	classDef default fill:#f2f0ff,line-height:1.2
	classDef first fill-opacity:0
	classDef last fill:#bfb6fc
```

实线是固定流向,**虚线是条件边**:`replan` 之后,要么回到 `executor` 继续循环,要么走到 `__end__` 结束。这正是「能循环、能重新规划」的可视化体现。

---

## 五、功能 2:Web UI(实时演示)

> **没有 key 也能看!** 没设置 `OPENAI_API_KEY` 时,本版会自动进入「**模拟模式(mock)**」:
> 流程骨架、状态流转、流式输出**全是真的**,只是「智能」部分用固定套路模拟、不联网、不调模型。
> 这样你现在就能完整体验整个 Web UI / 命令行的运行效果。填入 key 后自动切换为真实大模型 + 联网搜索。

```bash
# 无 key 直接看(模拟模式)
streamlit run app.py            # 网页里点「开始」即可看到完整流式过程
python plan_and_execute.py      # 命令行同理
```

想用**真实大模型 + 联网搜索**,需要 key(规划和推理都靠它)。两种给 key 方式任选其一:

**方式 A:终端先 export,再启动**

```bash
export OPENAI_API_KEY="你的key"
# 第三方兼容服务再加: export OPENAI_BASE_URL="https://你的服务地址/v1"
streamlit run app.py
```

**方式 B:直接启动,在网页左侧侧边栏里填 key**

```bash
streamlit run app.py
```

启动后浏览器会自动打开页面。你可以:

- 顶部看到这个 agent 的**执行流程图**(网页里用 mermaid.js 实时渲染);
- 输入任务,点「🚀 开始」;
- 在「实时过程」区**边跑边看**:Planner 拆出的步骤、Executor 调用了什么搜索、搜到了什么、模型怎么想、Replan 的判断;
- 最后给出「✅ 最终答复」。

> (可选)想要更稳的搜索,在侧边栏填 `TAVILY_API_KEY`(免费,[tavily.com](https://tavily.com)),否则默认用免费的 DuckDuckGo。

---

## 六、命令行版照常可用

不想开网页,直接命令行跑也行(和第二版体验一致):

```bash
export OPENAI_API_KEY="你的key"
python plan_and_execute.py
python plan_and_execute.py "对比一下 LangGraph 和 LlamaIndex 各自适合什么场景"
```

---

## 七、常见问题

- **导图要 key 吗?** 不要。`export_graph.py` 只看图结构,不运行节点。
- **`graph.png` 没生成?** 通常是没网或 mermaid.ink 被限流。不影响——`graph.mmd` 和 README 里的 Mermaid 已经够用。
- **没有 key 能用 Web UI 吗?** 能。会自动进「模拟模式」预览完整流程;填入 `OPENAI_API_KEY` 即切换为真实大模型 + 联网搜索。
- **DuckDuckGo 限流 / 搜不到?** 过会儿再试,或填 `TAVILY_API_KEY` 换 Tavily。
- **没有大模型 key 想体验?** 用第一版 `../langgraph_demo`(mock,免 key)。
