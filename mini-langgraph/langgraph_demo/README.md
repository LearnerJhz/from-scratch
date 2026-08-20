# LangGraph 智能体规划 Demo(Plan-and-Execute)

这是一个**最小可运行**的示例,用来直观理解:像 OpenHands / AutoGPT 这类自主智能体,
**拿到一个任务后是怎么"规划"再"执行"的**。

它实现了经典的 **Plan-and-Execute(先规划,后执行,再重新规划)** 范式:

```
任务 ──▶ Planner(拆解成步骤) ──▶ Executor(执行当前一步) ──▶ Replan(重新规划)
                                          ▲                          │
                                          └──────── 还没做完就回去 ◀──┘
                                                     做完了 ──▶ 结束
```

为了让你**零配置立刻跑起来**,默认使用"模拟大脑(mock)",不需要任何 API key。
等你有了大模型的 key,改个环境变量就能切换成"真实大模型"做规划。

---

## 一、环境要求

- macOS / Linux / Windows 均可
- Python 3.9 及以上(本项目已在系统自带的 **Python 3.9.6** 上验证通过)

检查你的 Python:

```bash
python3 --version
```

---

## 二、安装步骤(逐条解释)

> 下面每一步都给了"这一步在干嘛",方便你学习。所有命令都在本项目目录
> `langgraph_demo/` 里执行。

### 步骤 1:进入项目目录

```bash
cd /Users/bytedance/person/design/langgraph_demo
```

### 步骤 2:创建虚拟环境(venv)

虚拟环境 = 给这个项目单独开一个"隔离的 Python 房间",安装的库只在这个房间里,
**不会污染你系统的 Python**。`.venv` 是这个房间所在的文件夹名(约定俗成)。

```bash
python3 -m venv .venv
```

### 步骤 3:激活虚拟环境

激活后,你终端里的 `python` / `pip` 就都指向这个隔离房间了。

```bash
# macOS / Linux:
source .venv/bin/activate

# Windows (PowerShell):
# .venv\Scripts\Activate.ps1
```

> 激活成功后,命令行最前面会出现 `(.venv)` 字样。
> 以后每次新开终端要跑这个 demo,都要先执行这一步。
> 退出虚拟环境用:`deactivate`

### 步骤 4:升级 pip(可选但推荐)

`pip` 是 Python 的包管理器(类似 npm)。系统自带的版本可能太旧,升级一下更稳。

```bash
python -m pip install --upgrade pip
```

### 步骤 5:安装依赖

`requirements.txt` 里列了本项目需要的库。`-r` 表示"按这个文件里的清单安装"。

```bash
pip install -r requirements.txt
```

这一步会装上:

| 库 | 作用 |
|----|------|
| `langgraph` | 核心:把智能体流程编排成"状态图"(节点 + 条件边 + 循环) |
| `langchain` | LangChain 基础设施 |
| `langchain-openai` | 接入 OpenAI 兼容大模型(切换真实 LLM 时才用到) |

---

## 三、运行 Demo

### 方式 A:默认任务

```bash
python plan_and_execute.py
```

### 方式 B:自定义任务

```bash
python plan_and_execute.py "查询2024年欧洲杯冠军是谁,并算出决赛的比分差"
```

你会在终端看到智能体一步步的思考与执行过程,例如:

```
[Planner] 生成计划:
   1. 理解并分析任务:...
   2. 收集/检索完成任务所需的信息
   3. 基于信息执行核心操作
   4. 汇总结果并给出最终答复
[Executor] 执行:理解并分析任务:...
[Replan] 判断:还需继续,剩余 3 步。
...
[Replan] 判断:任务已完成。
最终答复:...
```

这就是"规划"在代码里真实发生的样子。

---

## 四、进阶:切换成"真实大模型"做规划

默认的 mock 是用固定套路模拟规划。想看**真正由大模型来拆解任务**,设置环境变量后再运行即可:

```bash
export OPENAI_API_KEY="你的key"
# 如果用的是第三方 OpenAI 兼容服务(如自建网关、国产模型代理),再加:
# export OPENAI_BASE_URL="https://你的服务地址/v1"
# export MODEL_NAME="gpt-4o-mini"   # 默认就是 gpt-4o-mini

python plan_and_execute.py "帮我写一篇关于咖啡历史的小科普,并列出3个冷知识"
```

脚本检测到 `OPENAI_API_KEY` 就会自动改用真实大模型(代码里的 `RealBrain`),
你会看到模型针对你的具体任务生成**真正有意义的、不一样的**步骤。

---

## 五、代码结构讲解(对照学习)

文件:`plan_and_execute.py`,核心是 4 块:

1. **State(状态)** —— `PlanExecuteState`
   在各节点之间流动的共享数据:`task`(任务)、`plan`(待办步骤)、
   `past_steps`(已做过的步骤+结果)、`response`(最终答复)。
   **LangGraph 的精髓就是"状态在图里流动并被各节点修改"。**

2. **Brain(大脑)** —— `MockBrain` / `RealBrain`
   提供相同的 3 个方法(`make_plan` / `execute` / `replan`),
   所以图结构完全不用改,只是换个"大脑"。这就是工程上常见的"可替换实现"。

3. **Graph(图)** —— `build_graph()`
   把三个节点连起来:
   - `planner → executor → replan`
   - 然后用**条件边** `should_continue`:有最终答复就 `END`,否则回到 `executor`。
   - 这条"回到 executor"的边,就是让智能体能**循环 + 重新规划**的关键。

4. **入口** —— `main()`
   组装大脑和图,塞入初始状态,调用 `app.invoke(...)` 跑完整个流程。
   `recursion_limit` 用来防止万一循环停不下来时无限执行。

---

## 六、常见问题

- **每次都要激活虚拟环境吗?**
  是的,新开终端跑之前先 `source .venv/bin/activate`。

- **想删掉重来?**
  直接删掉 `.venv` 文件夹即可,然后从步骤 2 重新走一遍。

- **没有 API key 能学到东西吗?**
  能。mock 模式已经完整展示了"规划→执行→重新规划→结束"的循环骨架,
  这正是这类智能体最核心的控制流。

---

## 七、文件清单

```
langgraph_demo/
├── plan_and_execute.py   # 主程序(带详细中文注释)
├── requirements.txt      # 依赖清单
├── README.md             # 本文档
└── .venv/                # 虚拟环境(自动生成,不用管)
```
