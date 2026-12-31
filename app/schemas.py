"""接口与 LLM 结构化输出的数据模型。"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

ChartType = Literal["bar", "line", "pie", "none"]
LayoutType = Literal["kpi", "trend", "comparison", "composition", "detail", "mixed"]
TrendType = Literal["up", "down", "flat"]


class ChartSeries(BaseModel):
    """图表中的一个数据系列。"""

    name: str = Field(description="系列展示名称（中文）")
    field: str = Field(description="对应结果集中的数值列名")


class ChartSpec(BaseModel):
    """大模型给出的图表配置（仅描述，不包含脚本）。"""

    type: ChartType = Field(description="图表类型：bar/line/pie/none")
    title: str = Field(description="图表标题")
    x_field: str | None = Field(default=None, description="作为维度（X 轴 / 饼图标签）的列名")
    series: list[ChartSeries] = Field(default_factory=list, description="数值系列列表")
    stacked: bool = Field(default=False, description="是否堆叠（多系列且为 bar/line 时有效）")
    horizontal: bool = Field(default=False, description="柱状图是否横向（排行类更适合横向）")
    unit: str | None = Field(default=None, description="数值单位，如 次 / 元 / 万元 / %")


class KpiItem(BaseModel):
    """看板顶部的关键指标卡。"""

    label: str = Field(description="指标名称，如 访店总次数")
    value: str = Field(description="指标值（带单位，如 128 次 / 23.5 万元），最多 12 字")
    hint: str | None = Field(default=None, description="一句话补充，如 较上月 +12% 或 覆盖 6 个区域")
    trend: TrendType | None = Field(default=None, description="趋势方向，用于配色，没有就留空")


class ClarifyTurn(BaseModel):
    """一轮澄清问答。"""

    question: str
    answer: str


class SQLPlan(BaseModel):
    """第一步：判断需求是否清晰，清晰则直接产出 SQL。"""

    reasoning: str = Field(description="简短取数思路")
    need_clarify: bool = Field(default=False, description="需求是否模糊到无法直接取数")
    clarify_question: str | None = Field(default=None, description="向用户澄清的问题，一次只问一件事")
    clarify_options: list[str] = Field(default_factory=list, description="2-4 个可直接点选的候选项")
    assumptions: list[str] = Field(default_factory=list, description="缺少的信息点，用于提示用户")
    sql: str = Field(default="", description="单条只读 SQL；需要澄清时留空")


class AnalysisPlan(BaseModel):
    """第二步：数据解读、版式与图表建议。"""

    title: str = Field(description="本次分析标题（不超过 20 字）")
    layout: LayoutType = Field(
        default="mixed",
        description="看板版式：kpi=只有关键指标；trend=时间趋势；comparison=排行对比；"
        "composition=占比构成；detail=明细清单；mixed=指标+图+表混合",
    )
    kpis: list[KpiItem] = Field(default_factory=list, description="2-4 个关键指标，无合适指标可为空")
    summary_markdown: str = Field(description="Markdown 结论：先给一句话核心结论，再给 2-4 条要点")
    chart: ChartSpec | None = Field(default=None, description="建议的图表；不需要图表时 type=none")
    followups: list[str] = Field(default_factory=list, description="2-3 个自然的追问，便于继续分析")


class AskRequest(BaseModel):
    question: str = Field(min_length=2, max_length=500, description="自然语言问题")
    format: Literal["json", "markdown", "html"] = Field(default="json", description="返回格式")
    max_rows: int | None = Field(default=None, ge=1, le=5000, description="本次查询返回行数上限")
    clarifications: list[ClarifyTurn] = Field(default_factory=list, description="此前澄清的问答")
    conversation_id: int | None = Field(default=None, description="会话 ID，用于保存历史")


class ClarifyInfo(BaseModel):
    question: str
    options: list[str] = Field(default_factory=list)
    missing: list[str] = Field(default_factory=list)


class AskResponse(BaseModel):
    status: Literal["ok", "clarify"] = "ok"
    question: str
    title: str | None = None
    layout: LayoutType | None = None
    kpis: list[KpiItem] = Field(default_factory=list)
    followups: list[str] = Field(default_factory=list)
    clarify: ClarifyInfo | None = None
    sql: str | None = None
    sql_reasoning: str | None = None
    summary_markdown: str | None = None
    columns: list[str] = Field(default_factory=list)
    rows: list[dict[str, Any]] = Field(default_factory=list)
    row_count: int = 0
    truncated: bool = False
    chart: ChartSpec | None = None
    chart_option: dict[str, Any] | None = None
    attempts: int = 0
    elapsed_ms: int = 0
    model: str = ""
