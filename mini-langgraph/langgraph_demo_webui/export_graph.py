"""
导出 agent 的执行流程图(让 agent「看得见」)
=============================================

LangGraph 把整个智能体建模成一张图,这个脚本就把那张图导出来:
  - 始终生成 `graph.mmd`(Mermaid 文本,可直接贴进 README / 任意 Markdown 渲染)
  - 顺便在终端打印同样的 Mermaid,方便你复制
  - 尝试生成 `graph.png`(需要联网,内部走 mermaid.ink 渲染;失败不影响前两项)

这一步【不需要 OPENAI_API_KEY】,因为画图只看图的「结构」,不真正运行节点。

运行:
    python export_graph.py
"""

from agent_core import export_mermaid, export_mermaid_png


def main():
    mermaid = export_mermaid()

    with open("graph.mmd", "w", encoding="utf-8") as f:
        f.write(mermaid)
    print("已生成 graph.mmd(Mermaid 文本)。内容如下,可直接贴进 README:\n")
    print(mermaid)

    print("\n正在尝试渲染 PNG(需联网)...")
    if export_mermaid_png("graph.png"):
        print("已生成 graph.png。")
    else:
        print("PNG 渲染失败(通常是没网或被限流)。不影响使用——graph.mmd 已经够用了。")


if __name__ == "__main__":
    main()
