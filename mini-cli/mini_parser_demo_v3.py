"""【v3·补齐标准库常见能力】在 v2 基础上加：默认值 / 必填 / 类型 / 开关两种写法。

相对 v2 新增：
  1. 默认值    ：选项/位置参数没给时，回填声明时的 default。
  2. 必填校验  ：required=True 的没给 → 报错退出（用法错误，退出码 2）。
  3. 类型转换  ：type=int / float / str... 带值选项会转换，转不动就报错。
  4. 开关两写法：--flag（→True）或 --flag=true/false（解析成 bool，写错报错）。
  5. 等号写法  ：--key=value 与 --key value 都支持。

运行示例：
  python3 -m cli.mini_parser_demo_v3 run start demo1 --times 3 --loud
  python3 -m cli.mini_parser_demo_v3 run start demo1 --loud=false
  python3 -m cli.mini_parser_demo_v3 run start            # 缺必填 task_id → 报错
  python3 -m cli.mini_parser_demo_v3 run start demo1 --times abc  # 类型错 → 报错
"""

from __future__ import annotations

from typing import Any, Callable, Optional

# ---- 把字符串解析成 bool（开关用 --flag=xxx 时）----
_TRUE = {"true", "1", "yes", "y", "on"}
_FALSE = {"false", "0", "no", "n", "off"}


def _parse_bool(raw: str, where: str) -> bool:
    low = raw.lower()
    if low in _TRUE:
        return True
    if low in _FALSE:
        return False
    raise SystemExit(f"{where}: 布尔值只能是 {sorted(_TRUE)} 或 {sorted(_FALSE)}，你给的是 '{raw}'")


class SubParsers:
    """独立的岔路口对象（同 v2）：路由表 + 记录选中项 + 递归下发。"""

    def __init__(self, dest: str):
        self.dest = dest
        self._name_parser_map: dict[str, "MiniParser"] = {}

    def add_parser(self, name: str) -> "MiniParser":
        sub = MiniParser(name=name)
        self._name_parser_map[name] = sub
        return sub

    def route(self, tokens: list[str], result: dict) -> dict:
        if not tokens:
            raise SystemExit(f"需要一个子命令 {list(self._name_parser_map)}")
        chosen, rest = tokens[0], tokens[1:]
        if chosen not in self._name_parser_map:
            raise SystemExit(f"未知子命令 '{chosen}'，可选 {list(self._name_parser_map)}")
        result[self.dest] = chosen
        return self._name_parser_map[chosen].parse(rest, result)


class MiniParser:
    def __init__(self, name: str = "cli"):
        self.name = name
        # 位置参数：每个是 {name, required, default}
        self._positionals: list[dict[str, Any]] = []
        # 选项：name -> {is_flag, default, required, type}
        self._options: dict[str, dict[str, Any]] = {}
        self._subparsers: Optional[SubParsers] = None

    # ---------- 声明阶段 ----------
    def add_positional(self, name: str, required: bool = True, default: Any = None) -> "MiniParser":
        self._positionals.append({"name": name, "required": required, "default": default})
        return self

    def add_option(
        self,
        name: str,
        is_flag: bool = False,
        default: Any = None,
        required: bool = False,
        type: Callable[[str], Any] = str,   # 带值选项的类型转换器（int/float/str...）
    ) -> "MiniParser":
        self._options[name] = {
            "is_flag": is_flag,
            "default": default,
            "required": required,
            "type": type,
        }
        return self

    def add_subparsers(self, dest: str) -> SubParsers:
        self._subparsers = SubParsers(dest=dest)
        return self._subparsers

    # ---------- 解析阶段 ----------
    def parse(self, tokens: list[str], result: Optional[dict] = None) -> dict:
        result = {} if result is None else result

        if self._subparsers is not None:
            return self._subparsers.route(tokens, result)

        seen: set[str] = set()          # 记录“哪些选项在命令行里真的出现过”
        pos_values: list[str] = []
        i = 0
        while i < len(tokens):
            tok = tokens[i]
            if tok.startswith("--"):
                # 先按 = 拆：--key=value → (key, "value")；--key → (key, None)
                body = tok[2:]
                if "=" in body:
                    key, inline = body.split("=", 1)
                else:
                    key, inline = body, None

                if key not in self._options:
                    raise SystemExit(f"{self.name}: 未知选项 --{key}")
                meta = self._options[key]
                where = f"{self.name}: --{key}"

                if meta["is_flag"]:
                    # 开关：--flag → True；--flag=true/false → 解析 bool
                    result[key] = True if inline is None else _parse_bool(inline, where)
                    i += 1
                else:
                    # 带值选项：优先用 --key=value 的内联值，否则吃下一个词
                    if inline is not None:
                        raw = inline
                        i += 1
                    else:
                        if i + 1 >= len(tokens):
                            raise SystemExit(f"{where}: 需要一个值")
                        raw = tokens[i + 1]
                        i += 2
                    # 类型转换：转不动就报错（这就是“写对”的校验）
                    try:
                        result[key] = meta["type"](raw)
                    except (ValueError, TypeError):
                        tname = getattr(meta["type"], "__name__", str(meta["type"]))
                        raise SystemExit(f"{where}: 值 '{raw}' 不是合法的 {tname}")
                seen.add(key)
            else:
                pos_values.append(tok)
                i += 1

        self._finalize_options(result, seen)
        self._finalize_positionals(result, pos_values)
        return result

    def _finalize_options(self, result: dict, seen: set[str]) -> None:
        """没出现过的选项：required 就报错，否则回填默认值。"""
        for name, meta in self._options.items():
            if name in seen:
                continue
            if meta["required"]:
                raise SystemExit(f"{self.name}: 缺少必填选项 --{name}")
            result[name] = meta["default"]

    def _finalize_positionals(self, result: dict, values: list[str]) -> None:
        """按声明顺序对号入座；给多了/必填给少了都报错，可选的回填默认值。"""
        if len(values) > len(self._positionals):
            extra = values[len(self._positionals):]
            raise SystemExit(f"{self.name}: 多余的位置参数 {extra}")
        for idx, spec in enumerate(self._positionals):
            if idx < len(values):
                result[spec["name"]] = values[idx]
            elif spec["required"]:
                raise SystemExit(f"{self.name}: 缺少必填位置参数 '{spec['name']}'")
            else:
                result[spec["name"]] = spec["default"]


def build() -> MiniParser:
    root = MiniParser("cli")
    sub = root.add_subparsers(dest="command")

    run = sub.add_parser("run")
    run_sub = run.add_subparsers(dest="run_action")

    start = run_sub.add_parser("start")
    start.add_positional("task_id")                              # 必填位置参数
    start.add_option("times", type=int, default=1)              # 带值 + 类型 + 默认
    start.add_option("repo", required=True)                     # 必填选项：不给就报错
    start.add_option("loud", is_flag=True, default=False)       # 开关：两种写法

    run_sub.add_parser("stop").add_positional("task_id")
    sub.add_parser("status").add_positional("task_id")
    return root


if __name__ == "__main__":
    import sys
    print("解析结果:", build().parse(sys.argv[1:]))
