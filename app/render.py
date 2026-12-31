"""结果渲染：Markdown 报表、接口结构与独立看板上下文。"""

from __future__ import annotations

import json
from typing import Any

from .agent.reporter import AgentResult

CHART_TYPE_LABELS = {"bar": "柱状图", "line": "折线图", "pie": "饼图", "none": "仅表格"}
LAYOUT_LABELS = {
    "kpi": "关键指标",
    "trend": "趋势",
    "comparison": "排行对比",
    "composition": "占比构成",
    "detail": "明细清单",
    "mixed": "综合分析",
}

FENCE = chr(96) * 3


def _escape_cell(value: Any) -> str:
    if value is None:
        return "-"
    return str(value).replace("|", "\\|").replace("\n", " ")


def rows_to_markdown_table(
    columns: list[str], rows: list[dict[str, Any]], limit: int = 50
) -> str:
    if not columns or not rows:
        return "_（无数据）_"
    head = "| " + " | ".join(columns) + " |"
    divider = "| " + " | ".join(["---"] * len(columns)) + " |"
    body = [
        "| " + " | ".join(_escape_cell(row.get(col)) for col in columns) + " |"
        for row in rows[:limit]
    ]
    table = "\n".join([head, divider, *body])
    if len(rows) > limit:
        table += f"\n\n_仅展示前 {limit} 行，共 {len(rows)} 行。_"
    return table


def to_markdown(result: AgentResult) -> str:
    chart_line = "无"
    if result.chart:
        chart_line = f"{CHART_TYPE_LABELS.get(result.chart.type, result.chart.type)} · {result.chart.title}"

    truncated = "（已截断）" if result.result.truncated else ""
    parts = [
        f"# {result.title}",
        "",
        f"> 问题：{result.question}  ",
        f"> 版式：{LAYOUT_LABELS.get(result.layout, result.layout)} · 模型：{result.model} · "
        f"耗时：{result.elapsed_ms} ms · 返回 {result.result.row_count} 行{truncated}  ",
        f"> 生成时间：{result.generated_at}",
        "",
    ]

    if result.kpis:
        parts.extend(["## 关键指标", ""])
        for kpi in result.kpis:
            hint = f"（{kpi.hint}）" if kpi.hint else ""
            parts.append(f"- **{kpi.label}**：{kpi.value} {hint}".rstrip())
        parts.append("")

    parts.extend(
        [
            "## 结论",
            "",
            result.summary_markdown.strip(),
            "",
            "## 图表建议",
            "",
            f"- {chart_line}",
            "",
            "## 执行 SQL",
            "",
            FENCE + "sql",
            result.sql.strip(),
            FENCE,
            "",
            "## 明细数据",
            "",
            rows_to_markdown_table(result.result.columns, result.result.rows),
            "",
        ]
    )

    if result.followups:
        parts.extend(["## 可以继续问", ""])
        parts.extend([f"- {item}" for item in result.followups])
        parts.append("")

    return "\n".join(parts)


def result_to_dict(result: AgentResult) -> dict[str, Any]:
    return {
        "status": "ok",
        "question": result.question,
        "title": result.title,
        "layout": result.layout,
        "kpis": [kpi.model_dump() for kpi in result.kpis],
        "followups": result.followups,
        "clarify": None,
        "sql": result.sql,
        "sql_reasoning": result.sql_reasoning,
        "summary_markdown": result.summary_markdown,
        "columns": result.result.columns,
        "rows": result.result.rows,
        "row_count": result.result.row_count,
        "truncated": result.result.truncated,
        "chart": result.chart.model_dump() if result.chart else None,
        "chart_option": result.chart_option,
        "attempts": result.attempts,
        "elapsed_ms": result.elapsed_ms,
        "model": result.model,
    }


def dashboard_context(result: AgentResult) -> dict[str, Any]:
    """渲染独立 HTML 看板所需上下文。"""
    return {
        "title": result.title,
        "question": result.question,
        "layout": result.layout,
        "kpis": [kpi.model_dump() for kpi in result.kpis],
        "followups": result.followups,
        "summary_markdown": result.summary_markdown,
        "sql": result.sql,
        "sql_reasoning": result.sql_reasoning,
        "columns": result.result.columns,
        "rows": result.result.rows,
        "row_count": result.result.row_count,
        "truncated": result.result.truncated,
        "chart": result.chart.model_dump() if result.chart else None,
        "chart_option_json": json.dumps(result.chart_option, ensure_ascii=False)
        if result.chart_option
        else "null",
        "model": result.model,
        "elapsed_ms": result.elapsed_ms,
        "generated_at": result.generated_at,
    }
