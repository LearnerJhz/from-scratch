# LangGraph 智能体规划 Demo —— 真实联网搜索版

这是 `langgraph_demo`(mock 版)的进阶版本。区别在于:**执行每一步时,智能体会真的去联网搜索**,
更接近 OpenHands 这类真实自主智能体的工作方式。

依然是经典的 **Plan-and-Execute** 范式,只是把"模拟执行"换成了"带真实搜索工具的 ReAct 子agent":

```
任务 ──▶ Planner(真实大模型拆解步骤)
      ──▶ Executor(带【真实网页搜索】工具的 ReAct 子agent,逐步执行)
      ──▶ Replan(真实大模型判断:完成?还是继续?)
            ▲                                  │
            └──────────── 没完成就回去 ◀────────┘
                          完成了 ──▶ 结束
```

---

## 一、和 mock 版的关键差异

| | mock 版(`../langgraph_demo`) | 本版(真实搜索) |
|---|---|---|
| 规划 | 固定套路模拟 | **真实大模型**拆解 |
| 执行 | 返回假结果 | **真的联网搜索** + 大模型推理 |
| 是否需要大模型 key | 不需要 | **需要**(规划和推理都靠它) |
| 搜索 key | 无 | DuckDuckGo 免费无需 key;Tavily 可选 |

> 学习顺序建议:先在 mock 版看懂"规划循环"的骨架,再来这一版看"真 agent"长啥样。

---

## 二、环境要求

- Python 3.9+(已在 **Python 3.9.6** 验证)
- **一个大模型**(OpenAI 或任意 OpenAI 兼容服务)——这是本版必需项
- 搜索:默认 DuckDuckGo,**免费、无需 key**(联网即可)

---

## 三、安装步骤

> 所有命令都在本目录 `langgraph_demo_realsearch/` 里执行。

```bash
# 1. 进入目录
cd /Users/bytedance/person/design/langgraph_demo_realsearch

# 2. 创建虚拟环境(隔离的 Python 房间,不污染系统)
python3 -m venv .venv

# 3. 激活虚拟环境(成功后命令行前面会出现 (.venv))
source .venv/bin/activate          # Windows: .venv\Scripts\Activate.ps1

# 4. 升级 pip(可选)
python -m pip install --upgrade pip

# 5. 安装依赖
pip install -r requirements.txt
```

装上的库(比 mock 版多了搜索相关):

| 库 | 作用 |
|----|------|
| `langgraph` | 把智能体编排成状态图;还提供 `create_react_agent`(会用工具的 agent) |
| `langchain` / `langchain-openai` | 大模型接入 |
| `langchain-community` | 提供 DuckDuckGo 搜索工具 |
| `ddgs` | DuckDuckGo 搜索的底层实现(免费无 key) |
| `langchain-tavily` | 可选:更稳定的 Tavily 搜索(需免费 key) |

---

## 四、配置大模型(必需)

本版必须有大模型才能跑。设置环境变量后再运行:

```bash
export OPENAI_API_KEY="你的key"

# 如果用第三方 OpenAI 兼容服务(自建网关 / 国产模型代理等),再加这一行:
# export OPENAI_BASE_URL="https://你的服务地址/v1"

# 可选:指定模型名(默认 gpt-4o-mini)
# export MODEL_NAME="gpt-4o-mini"
```

> 没有设置 `OPENAI_API_KEY` 时,脚本会给出清晰的提示并退出,不会乱报错。

### (可选)用更稳定的 Tavily 搜索

DuckDuckGo 免费但偶尔会被限流。如果想更稳,去 [tavily.com](https://tavily.com) 申请免费 key:

```bash
export TAVILY_API_KEY="你的tavily_key"
```

设置后脚本会**自动优先用 Tavily**,否则默认用 DuckDuckGo。

---

## 五、运行

```bash
# 默认任务
python plan_and_execute.py

# 自定义任务(联网类问题最能体现效果)
python plan_and_execute.py "查询2024年欧洲杯冠军是谁,并算出决赛的比分差"
python plan_and_execute.py "对比一下 LangGraph 和 LlamaIndex 各自适合什么场景"
```

运行时你会看到:规划出步骤后,Executor 这一步会**真的去搜索网页**,再把搜到的内容交给大模型总结,
最后 Replan 判断是否完成。这就是真实 agent "边查边做"的过程。

而且这一版是**流式输出**的:你不用等整步跑完,而是能**实时**看到 Executor 内部
"思考 → 调用搜索 → 看返回 → 再思考"一条条冒出来,例如:

```
[Executor] 正在执行(可联网搜索):查清 2024 欧洲杯冠军
   ↳ 🔍 调用搜索:Euro 2024 final winner score
   ↳ 📄 搜索返回:Spain beat England 2-1 in the final …
   ↳ 🤖 模型思考:2024 年欧洲杯冠军是西班牙,决赛 2-1 战胜英格兰。
```

---

## 流式输出(streaming)是怎么做的

这一版把 `.invoke`(跑完才一次性返回)换成了 `.stream`(边跑边吐),分**两层**:

- **外层(整张图)**:`main()` 里用 `app.stream(..., stream_mode="updates")` 驱动循环。
  每个节点(planner / executor / replan)**一完成就立刻**把输出吐出来,所以你能实时看到规划循环推进。
- **内层(Executor 子agent)**:`execute_node` 里用 `executor_agent.stream(..., stream_mode="updates")`,
  实时打印 ReAct 子agent 的每一步:调用了什么搜索、搜到了什么、模型怎么想。

> `stream_mode="updates"` 表示"每次有节点产出新内容就给一块",非常适合做这种过程展示。
> (另有 `stream_mode="values"` 给完整状态快照、`"messages"` 给 token 级流式,可自行替换体验。)

---

## 六、代码结构讲解(对照 `plan_and_execute.py`)

和 mock 版相比,核心变化在 Executor:

1. **`build_search_tool()`** —— 真实搜索工具
   有 `TAVILY_API_KEY` 用 Tavily,否则用 DuckDuckGo。返回一个 LangChain"工具"对象。

2. **`create_react_agent(llm, [search_tool])`** —— 会用工具的子agent
   这是 LangGraph 自带的 ReAct 智能体:内部自动循环「思考 → 调用搜索 → 看结果 → 再思考」,
   直到能回答这一步。**Executor 节点就是把"当前步骤"丢给它去真实执行。**

3. **Planner / Replan** —— 用真实大模型 + `with_structured_output`
   通过 Pydantic 模型(`Plan` / `FinalOrReplan`)强制模型按结构化格式输出,规划才稳定可解析。

4. **图结构** —— 和 mock 版完全一样
   `planner → executor → replan`,外加一条**条件边**:完成就 `END`,否则回到 `executor`。
   这说明:**换"执行能力"不需要改流程骨架**,这正是好的 agent 架构的体现。

---

## 七、常见问题

- **DuckDuckGo 报限流 / 搜不到?**
  免费搜索偶发限流,过一会儿再试,或配置 `TAVILY_API_KEY` 换成 Tavily。

- **想验证联网是否正常(不耗大模型)?**

```bash
python -c "from langchain_community.tools import DuckDuckGoSearchResults; print(DuckDuckGoSearchResults().invoke('hello world news'))"
```

- **没有大模型 key 能跑吗?**
  这一版不行(需要它做规划和推理)。想免 key 体验规划骨架,请用 mock 版 `../langgraph_demo`。

---

## 八、文件清单

```
langgraph_demo_realsearch/
├── plan_and_execute.py   # 主程序:真实联网搜索 + 大模型规划(带详细中文注释)
├── requirements.txt      # 依赖清单
├── README.md             # 本文档
└── .venv/                # 虚拟环境(自动生成)
```
