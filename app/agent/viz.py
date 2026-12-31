"""把大模型给出的图表配置转换成 ECharts option（前端可直接渲染）。

图表字段由模型选择，但最终结构在代码中生成，避免模型直接输出 JS。
"""

from __future__ import annotations

from typing import Any

from ..schemas import ChartSpec

PALETTE = [
    "#4f7cff",
    "#22c1a4",
    "#ffb340",
    "#ff6b81",
    "#9b8cff",
    "#3ad0f5",
    "#c9d258",
    "#ff8f5a",
]

_TEXT_COLOR = "#5b6b84"
_SPLIT_LINE = "#e8edf5"


def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _numeric_columns(columns: list[str], rows: list[dict[str, Any]]) -> list[str]:
    numeric: list[str] = []
    for col in columns:
        values = [row.get(col) for row in rows if row.get(col) is not None]
        if values and all(_is_number(v) for v in values):
            numeric.append(col)
    return numeric


def build_chart_option(
    spec: ChartSpec | None,
    columns: list[str],
    rows: list[dict[str, Any]],
) -> dict[str, Any] | None:
    """生成 ECharts option；无法成图时返回 None（前端只展示表格）。"""
    if not spec or spec.type == "none" or not rows or not columns:
        return None

    numeric = _numeric_columns(columns, rows)
    if not numeric:
        return None

    # 维度列：模型指定且存在 → 使用；否则取第一个非数值列；再退化为行序号
    x_field = spec.x_field if spec.x_field in columns else None
    if x_field is None:
        x_field = next((c for c in columns if c not in numeric), None)

    categories = [str(row.get(x_field)) if x_field else str(i + 1) for i, row in enumerate(rows)]

    series_fields = [s for s in spec.series if s.field in numeric]
    if not series_fields:
        series_fields = [s for s in spec.series if s.field in columns]
    if not series_fields:
        from ..schemas import ChartSeries

        series_fields = [ChartSeries(name=col, field=col) for col in numeric[:2]]

    title = spec.title or "查询结果"
    unit_suffix = f"（{spec.unit}）" if spec.unit else ""

    if spec.type == "pie":
        field = series_fields[0].field
        data = [
            {"name": categories[i], "value": row.get(field)}
            for i, row in enumerate(rows)
        ]
        return {
            "color": PALETTE,
            "tooltip": {"trigger": "item"},
            "legend": {
                "type": "scroll",
                "top": 4,
                "textStyle": {"color": _TEXT_COLOR, "fontSize": 12},
            },
            "title": {
                "text": title + unit_suffix,
                "left": 4,
                "top": 0,
                "textStyle": {"fontSize": 14, "color": "#1f2d3d", "fontWeight": 600},
            },
            "series": [
                {
                    "name": series_fields[0].name,
                    "type": "pie",
                    "radius": ["40%", "66%"],
                    "center": ["50%", "58%"],
                    "avoidLabelOverlap": True,
                    "itemStyle": {"borderRadius": 6, "borderColor": "#fff", "borderWidth": 2},
                    "label": {"formatter": "{b}\n{d}%", "color": _TEXT_COLOR, "fontSize": 12},
                    "data": data,
                }
            ],
        }

    chart_type = spec.type if spec.type in ("bar", "line") else "bar"
    horizontal = bool(spec.horizontal and chart_type == "bar")
    series = []
    for item in series_fields:
        entry: dict[str, Any] = {
            "name": item.name,
            "type": chart_type,
            "data": [row.get(item.field) for row in rows],
            "emphasis": {"focus": "series"},
        }
        if chart_type == "bar":
            entry["barMaxWidth"] = 26
            entry["itemStyle"] = {
                "borderRadius": [0, 6, 6, 0] if horizontal else [6, 6, 0, 0]
            }
            entry["stack"] = "total" if spec.stacked and len(series_fields) > 1 else None
        else:
            entry["smooth"] = True
            entry["symbolSize"] = 6
            entry["stack"] = "total" if spec.stacked and len(series_fields) > 1 else None
            entry["areaStyle"] = {"opacity": 0.12}
        if entry["stack"] is None:
            entry.pop("stack")
        series.append(entry)

    category_axis = {
        "type": "category",
        "data": categories,
        "axisTick": {"show": False},
        "axisLine": {"lineStyle": {"color": _SPLIT_LINE}},
        "axisLabel": {
            "color": _TEXT_COLOR,
            "fontSize": 12,
            "interval": 0,
            "hideOverlap": True,
            "rotate": 0 if horizontal else (30 if len(categories) > 8 else 0),
        },
    }
    value_axis = {
        "type": "value",
        "splitLine": {"lineStyle": {"color": _SPLIT_LINE, "type": "dashed"}},
        "axisLabel": {"color": _TEXT_COLOR, "fontSize": 12},
    }

    return {
        "color": PALETTE,
        "title": {
            "text": title + unit_suffix,
            "left": 4,
            "top": 0,
            "textStyle": {"fontSize": 14, "color": "#1f2d3d", "fontWeight": 600},
        },
        "tooltip": {"trigger": "axis", "axisPointer": {"type": "shadow"}},
        "legend": {
            "type": "scroll",
            "top": 0,
            "right": 0,
            "textStyle": {"color": _TEXT_COLOR, "fontSize": 12},
        },
        "grid": {"left": 8, "right": 16, "top": 56, "bottom": 8, "containLabel": True},
        "xAxis": value_axis if horizontal else category_axis,
        "yAxis": category_axis if horizontal else value_axis,
        "series": series,
    }
