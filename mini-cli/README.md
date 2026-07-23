# 从 0 手写一个命令行解析器（迷你 argparse）

这份笔记记录如何**不依赖标准库 `argparse`**，手写一个支持
「子命令 / 嵌套子命令 / 默认值 / 必填 / 类型校验 / 开关两种写法」的命令行解析器，
用来彻底搞懂 Python `argparse` 的底层原理。

对应两个可运行文件：

| 文件 | 主题 | 一句话 |
|---|---|---|
| `mini_parser_demo_v2.py` | **岔路口 + 递归** | 把「子命令路由表」抽成独立对象 `SubParsers`，看清 `add_subparsers` 的真正职责 |
| `mini_parser_demo_v3.py` | **补齐标准库能力** | 在 v2 上加：默认值 / 必填校验 / 类型转换 / 开关两种写法（`--flag` 与 `--flag=true`） |

> 下文命令均假设已 `cd` 到本目录（`mini-cli/`）后直接用 `python3 文件名` 运行。

---

## 一、v2：岔路口 + 递归（argparse 的真正内核）

### 关键点
- `add_subparsers(dest)`：**创建一个独立的路由对象 `SubParsers` 并返回它**。
  调用方必须在**返回的对象**上 `add_parser(...)`——这和真 argparse 完全一致。
- `SubParsers.route()`：**选一条路 → 记下选择(`result[dest]=chosen`) → 把剩下的词
  递归交给对应子 parser**。因为子 parser 里可能又挂了一个 `SubParsers`，所以能无限嵌套。
- 最终结果是一个**扁平 dict**（不管嵌套多深），对应 argparse 的 `Namespace`。

### 与真 argparse 的对应关系

| 概念 | 真 argparse | 本仓库 v2 |
|---|---|---|
| 岔路口装置（对象） | `_SubParsersAction` | `SubParsers` |
| 装装置的动作 | `parser.add_subparsers()` | `MiniParser.add_subparsers()` |
| 路由表 | `_name_parser_map` | `_name_parser_map` |
| 选路 + 递归 | `__call__` 里 `parse_known_args(rest)` | `route()` 里 `parse(rest, result)` |
| 记录选中项 | `setattr(namespace, dest, name)` | `result[dest] = chosen` |

### 运行验证（复制整段到终端）

```bash
cd /from-scratch/mini-cli && \
echo "== 1. 嵌套 + 选项 ==" && python3 mini_parser_demo_v2.py run start demo1 --times 3 --loud; \
echo "== 2. 另一条二级子命令 ==" && python3 mini_parser_demo_v2.py run stop demo1; \
echo "== 3. 平级子命令 status ==" && python3 mini_parser_demo_v2.py status demo1
```

预期输出（结果是扁平 dict，`command`/`run_action` 记录每一层选了哪条岔路）：

```
== 1. 嵌套 + 选项 ==
解析结果: {'command': 'run', 'run_action': 'start', 'times': '3', 'loud': True, 'task_id': 'demo1'}
== 2. 另一条二级子命令 ==
解析结果: {'command': 'run', 'run_action': 'stop', 'task_id': 'demo1'}
== 3. 平级子命令 status ==
解析结果: {'command': 'status', 'task_id': 'demo1'}
```

---

## 二、v3：补齐默认值 / 必填 / 类型 / 开关两种写法

在 v2 基础上，`add_option` / `add_positional` 支持更多声明：

```python
start.add_positional("task_id")                    # 必填位置参数
start.add_option("times", type=int, default=1)     # 带值 + 类型转换 + 默认值
start.add_option("repo", required=True)            # 必填选项，不给就报错
start.add_option("loud", is_flag=True, default=False)  # 开关，支持两种写法
```

### 三块能力的实现精髓
1. **默认值**：解析时用一个 `seen` 集合记录「谁出现过」；解析完，凡是没出现过的选项，
   就回填声明时的 `default`。
2. **必填校验**：解析完，没出现过又标了 `required` 的选项 → 报错退出；位置参数给少了
   （必填）或给多了 → 报错。（默认值与必填是同一枚硬币的两面：没给时要么补默认、要么报错。）
3. **开关两种写法 + 类型校验**：先按 `=` 把 token 拆成 `key` 和内联值 `inline`：
   - `--flag`（`inline=None`）→ `True`
   - `--flag=true/false`（`inline="true"`）→ 走 `_parse_bool`，写错就报错
   - 带值选项 `--key value` 与 `--key=value` 都支持；值交给 `type(...)` 转换，转不动就报错

### 与真 argparse 的写法对应

| 本仓库 v3 | argparse 等价 |
|---|---|
| `add_option("times", type=int, default=1)` | `add_argument("--times", type=int, default=1)` |
| `add_option("repo", required=True)` | `add_argument("--repo", required=True)` |
| `add_option("loud", is_flag=True)` | `add_argument("--loud", action="store_true")` |
| `--key value` / `--key=value` | argparse 同样两种都支持 |
| 缺必填 → 退出 | argparse 用退出码 `2`（本仓库用 `SystemExit` 默认 `1`） |

### 运行验证（复制整段到终端，8 个场景一次跑完）

```bash
cd /from-scratch/mini-cli && \
echo "== 1. 全给：times转int、loud开关、repo必填都满足 ==" && python3 mini_parser_demo_v3.py run start demo1 --repo /tmp --times 3 --loud; \
echo "== 2. 走默认值：不给 times(默认1) 和 loud(默认False) ==" && python3 mini_parser_demo_v3.py run start demo1 --repo /tmp; \
echo "== 3. 开关等号写法 --loud=false ==" && python3 mini_parser_demo_v3.py run start demo1 --repo /tmp --loud=false; \
echo "== 4. 选项等号写法 --times=9 ==" && python3 mini_parser_demo_v3.py run start demo1 --repo=/tmp --times=9; \
echo "== 5. 缺必填选项 --repo → 报错(退出码) ==" ; python3 mini_parser_demo_v3.py run start demo1; echo "  退出码: $?"; \
echo "== 6. 缺必填位置参数 task_id → 报错 ==" ; python3 mini_parser_demo_v3.py run start --repo /tmp; echo "  退出码: $?"; \
echo "== 7. 类型写错 --times abc → 报错 ==" ; python3 mini_parser_demo_v3.py run start demo1 --repo /tmp --times abc; echo "  退出码: $?"; \
echo "== 8. 开关值写错 --loud=maybe → 报错 ==" ; python3 mini_parser_demo_v3.py run start demo1 --repo /tmp --loud=maybe; echo "  退出码: $?"
```

预期输出：

```
== 1. 全给：times转int、loud开关、repo必填都满足 ==
解析结果: {'command': 'run', 'run_action': 'start', 'repo': '/tmp', 'times': 3, 'loud': True, 'task_id': 'demo1'}
== 2. 走默认值：不给 times(默认1) 和 loud(默认False) ==
解析结果: {'command': 'run', 'run_action': 'start', 'repo': '/tmp', 'times': 1, 'loud': False, 'task_id': 'demo1'}
== 3. 开关等号写法 --loud=false ==
解析结果: {'command': 'run', 'run_action': 'start', 'repo': '/tmp', 'loud': False, 'times': 1, 'task_id': 'demo1'}
== 4. 选项等号写法 --times=9 ==
解析结果: {'command': 'run', 'run_action': 'start', 'repo': '/tmp', 'times': 9, 'loud': False, 'task_id': 'demo1'}
== 5. 缺必填选项 --repo → 报错(退出码) ==
start: 缺少必填选项 --repo
  退出码: 1
== 6. 缺必填位置参数 task_id → 报错 ==
start: 缺少必填位置参数 'task_id'
  退出码: 1
== 7. 类型写错 --times abc → 报错 ==
start: --times: 值 'abc' 不是合法的 int
  退出码: 1
== 8. 开关值写错 --loud=maybe → 报错 ==
start: --loud: 布尔值只能是 ['1', 'on', 'true', 'y', 'yes'] 或 ['0', 'false', 'n', 'no', 'off']，你给的是 'maybe'
  退出码: 1
```

---

## 三、关于这套 `echo "== 说明 =="` 写法

上面的验证命令用了一个很顺手的小技巧，值得收藏：

- **`echo "== 说明 =="`**：在每条命令前打一行标题，输出里就能一眼分清哪段是哪个场景。
- **`&&` 与 `;` 的区别**：
  - `A && B`：A 成功（退出码 0）才执行 B —— 用于「正常应当成功」的链。
  - `A ; B`：不管 A 成功失败都执行 B —— 用于「预期会报错」的场景，好接着看下一个。
- **`echo "退出码: $?"`**：`$?` 是上一条命令的退出码。验证「报错场景」时，用它确认程序
  确实以非 0 退出，而不是偷偷成功了。
- **行尾 `\`**：把多行拼成一条长命令，方便整段复制粘贴。

一句话：**标题 + 分隔 + 打印退出码**，让一段脚本既能展示「成功路径」又能展示「失败路径」，
自带说明、一眼看懂——很适合做可复现的验证/演示。

## 四、延伸（还没做，想继续可加）

- 自动生成 `--help` 文本（标准库最后一块拼图）。
- 报错退出码对齐 argparse 的 `2`（用法错误）。
- 选项缩写（`--ti` 匹配 `--times`）、互斥组（`--only` 与 `--from` 二选一）。
