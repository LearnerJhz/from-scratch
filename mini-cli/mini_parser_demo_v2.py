"""【v2·对齐 argparse 结构】把"路由表"抽成独立对象 SubParsers。

对比 v1(mini_parser_demo.py)：v1 让 parser 自己兼任岔路口，导致 add_subparsers
几乎是空壳。这里把岔路口独立成一个 SubParsers 对象（对应 argparse 的
_SubParsersAction），于是 add_subparsers 终于"名副其实"：

  它负责【创建那张路由表对象】并【返回它】，你必须在【它】身上 add_parser。

这正是 argparse 的真实结构：
  sub = parser.add_subparsers(dest=...)   # sub 是独立的路由对象
  sub.add_parser("run")                   # 往路由对象里加子命令

运行：
  python3 -m cli.mini_parser_demo_v2 run start demo1 --times 3 --loud
"""

from __future__ import annotations


class SubParsers:
    """独立的"岔路口"对象：一张 名字→子parser 的路由表 + 记录选中项存哪(dest)。

    对应 argparse 的 _SubParsersAction。它自己不解析选项/位置参数，
    只负责"根据第一个词选一条岔路，把剩下的词递归交给对应子 parser"。
    """

    def __init__(self, dest: str):
        self.dest = dest                       # 选中的子命令名存到结果 dict 的哪个键
        self._name_parser_map: dict[str, "MiniParser"] = {}  # 路由表本体

    def add_parser(self, name: str) -> "MiniParser":
        # 现造一个全新 MiniParser，登记进路由表，并返回它（好让它继续被配置）。
        sub = MiniParser(name=name)
        self._name_parser_map[name] = sub
        return sub

    def route(self, tokens: list[str], result: dict) -> dict:
        """岔路口的核心：选一条路 → 记下选择 → 把剩下的词递归交出去。"""
        if not tokens:
            raise SystemExit(f"需要一个子命令 {list(self._name_parser_map)}")
        chosen, rest = tokens[0], tokens[1:]
        if chosen not in self._name_parser_map:
            raise SystemExit(f"未知子命令 '{chosen}'，可选 {list(self._name_parser_map)}")
        result[self.dest] = chosen                          # ① 记下"选了哪条"
        return self._name_parser_map[chosen].parse(rest, result)  # ② 递归下去


class MiniParser:
    def __init__(self, name: str = "cli"):
        self.name = name
        self._positionals: list[str] = []
        self._options: dict[str, dict] = {}
        self._subparsers: SubParsers | None = None   # ← 现在最多挂一个 SubParsers 对象

    def add_positional(self, name: str) -> "MiniParser":
        self._positionals.append(name)
        return self

    def add_option(self, name: str, is_flag: bool = False, default=None) -> "MiniParser":
        self._options[name] = {"is_flag": is_flag, "default": default}
        return self

    def add_subparsers(self, dest: str) -> SubParsers:
        # 名副其实了：创建独立的路由对象，挂到自己身上，并【把它返回】。
        # 调用方必须在【返回的 SubParsers】上 add_parser —— 和 argparse 一模一样。
        self._subparsers = SubParsers(dest=dest)
        return self._subparsers

    def parse(self, tokens: list[str], result: dict | None = None) -> dict:
        result = {} if result is None else result

        # 有岔路口 → 把活儿整个甩给 SubParsers 对象（它内部会递归回 parse）。
        if self._subparsers is not None:
            return self._subparsers.route(tokens, result)

        # 叶子解析器：消化位置参数 + 选项（和 v1 相同）。
        for opt, meta in self._options.items():
            result.setdefault(opt, meta["default"])
        pos_values: list[str] = []
        i = 0
        while i < len(tokens):
            tok = tokens[i]
            if tok.startswith("--"):
                key = tok[2:]
                if key not in self._options:
                    raise SystemExit(f"{self.name}: 未知选项 --{key}")
                if self._options[key]["is_flag"]:
                    result[key] = True
                    i += 1
                else:
                    result[key] = tokens[i + 1]
                    i += 2
            else:
                pos_values.append(tok)
                i += 1
        for name, value in zip(self._positionals, pos_values):
            result[name] = value
        return result


def build() -> MiniParser:
    root = MiniParser("cli")
    sub = root.add_subparsers(dest="command")   # ← sub 是独立路由对象，必须接住它

    run = sub.add_parser("run")                 # ← 在路由对象上加子命令
    run_sub = run.add_subparsers(dest="run_action")  # 嵌套：run 也开一个岔路口
    start = run_sub.add_parser("start")
    start.add_positional("task_id")
    start.add_option("times", default="1")
    start.add_option("loud", is_flag=True, default=False)
    run_sub.add_parser("stop").add_positional("task_id")

    sub.add_parser("status").add_positional("task_id")
    return root


if __name__ == "__main__":
    import sys
    print("解析结果:", build().parse(sys.argv[1:]))
