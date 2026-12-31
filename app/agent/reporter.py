"""Agent 主流程：澄清 → SQL → 取数 → 版式/指标/图表。"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from datetime import date
from typing import Any, Sequence

from langchain_core.exceptions import OutputParserException
from langchain_core.output_parsers import PydanticOutputParser
from langchain_core.prompts import ChatPromptTemplate
from langchain_core.runnables import Runnable

from ..config import get_settings
from ..db import QueryResult, describe_schema, execute_query
from ..errors import LLMOutputError, QueryExecutionError, SQLGuardError
from ..schemas import AnalysisPlan, ChartSpec, ClarifyTurn, KpiItem, SQLPlan
from .llm import get_llm
from .prompts import (
    ANALYSIS_HUMAN_PROMPT,
    ANALYSIS_SYSTEM_PROMPT,
    SQL_HUMAN_PROMPT,
    SQL_SYSTEM_PROMPT,
)
from .viz import build_chart_option

ROW_PREVIEW_LIMIT = 120


def _friendly_llm_error(exc: Exception) -> str:
    """把常见的模型服务错误翻译成可操作的提示。"""
    text = str(exc)
    lowered = text.lower()
    if "insufficient balance" in lowered or "402" in text:
        return "DeepSeek 账户余额不足，请充值后重试"
    if "401" in text or "invalid api key" in lowered:
        return "DeepSeek API Key 无效或已过期，请更新 .env 后重启"
    if "429" in text or "rate limit" in lowered:
        return "DeepSeek 请求过于频繁，请稍后重试"
    if "timeout" in lowered or "timed out" in lowered:
        return "DeepSeek 响应超时，请重试"
    return text


@dataclass
class ClarifyRequest:
    """需求模糊时先反问，不执行 SQL。"""

    question: str
    clarify_question: str
    options: list[str]
    missing: list[str]
    elapsed_ms: int
    model: str


@dataclass
class AgentResult:
    """一次问答的完整产物。"""

    question: str
    title: str
    layout: str
    kpis: list[KpiItem]
    followups: list[str]
    sql: str
    sql_reasoning: str
    summary_markdown: str
    result: QueryResult
    chart: ChartSpec | None
    chart_option: dict[str, Any] | None
    attempts: int
    elapsed_ms: int
    model: str
    generated_at: str = field(default_factory=lambda: time.strftime("%Y-%m-%d %H:%M:%S"))


class ReportAgent:
    """把「澄清 → 取数 → 解读」串成一条 LangChain 链路。"""

    def __init__(self) -> None:
        settings = get_settings()
        self.settings = settings
        self.llm = get_llm()
        self.model = settings.deepseek_model

        sql_parser = PydanticOutputParser(pydantic_object=SQLPlan)
        self.sql_format_instructions = sql_parser.get_format_instructions()
        self.sql_chain: Runnable = (
            ChatPromptTemplate.from_messages(
                [("system", SQL_SYSTEM_PROMPT), ("human", SQL_HUMAN_PROMPT)]
            )
            | self.llm
            | sql_parser
        )

        analysis_parser = PydanticOutputParser(pydantic_object=AnalysisPlan)
        self.analysis_format_instructions = analysis_parser.get_format_instructions()
        self.analysis_chain: Runnable = (
            ChatPromptTemplate.from_messages(
                [("system", ANALYSIS_SYSTEM_PROMPT), ("human", ANALYSIS_HUMAN_PROMPT)]
            )
            | self.llm
            | analysis_parser
        )

    # ------------------------------------------------------------------ 对外入口
    def ask(
        self,
        question: str,
        max_rows: int | None = None,
        clarifications: Sequence[ClarifyTurn] | None = None,
    ) -> AgentResult | ClarifyRequest:
        started = time.perf_counter()
        schema_text = describe_schema().prompt_text
        clarify_text = _format_clarifications(clarifications or [])
        feedback = "第一次尝试，无历史错误。"
        plan = self._plan(question, schema_text, clarify_text, feedback)

        query: QueryResult | None = None
        attempts = 0
        last_error = ""
        for attempt in range(1, self.settings.max_sql_attempts + 1):
            attempts = attempt
            if plan.need_clarify and (plan.clarify_question or plan.assumptions):
                return ClarifyRequest(
                    question=question,
                    clarify_question=plan.clarify_question or "能再具体描述一下你想看的数据吗？",
                    options=plan.clarify_options[:4],
                    missing=plan.assumptions[:3],
                    elapsed_ms=int((time.perf_counter() - started) * 1000),
                    model=self.model,
                )

            if not plan.sql.strip():
                raise LLMOutputError(
                    f"现有数据无法回答该问题：{plan.reasoning or '未给出原因'}"
                )

            try:
                query = execute_query(plan.sql, max_rows=max_rows)
                break
            except (SQLGuardError, QueryExecutionError) as exc:
                last_error = f"上一次生成的 SQL 执行失败：{exc}"
                feedback = last_error + "\n请修正 SQL（注意字段名、GROUP BY、日期函数）后重试。"
                plan = self._plan(question, schema_text, clarify_text, feedback)

        if query is None:
            raise QueryExecutionError(
                f"连续 {self.settings.max_sql_attempts} 次生成 SQL 均失败。最后一次错误：{last_error}"
            )

        analysis = self._analyze(question, plan, query, clarify_text)
        chart = analysis.chart if analysis.chart and analysis.chart.type != "none" else None
        chart_option = build_chart_option(chart, query.columns, query.rows)

        return AgentResult(
            question=question,
            title=analysis.title or "数据分析结果",
            layout=analysis.layout,
            kpis=analysis.kpis[:4],
            followups=analysis.followups[:3],
            sql=plan.sql,
            sql_reasoning=plan.reasoning,
            summary_markdown=analysis.summary_markdown,
            result=query,
            chart=chart,
            chart_option=chart_option,
            attempts=attempts,
            elapsed_ms=int((time.perf_counter() - started) * 1000),
            model=self.model,
        )

    # -------------------------------------------------------------- NL → SQL
    def _plan(self, question: str, schema_text: str, clarify_text: str, feedback: str) -> SQLPlan:
        try:
            return self.sql_chain.invoke(
                {
                    "today": date.today().isoformat(),
                    "schema": schema_text,
                    "question": question,
                    "clarifications": clarify_text,
                    "feedback": feedback,
                    "format_instructions": self.sql_format_instructions,
                }
            )
        except OutputParserException as exc:
            raise LLMOutputError(f"模型输出无法解析为规定 JSON：{exc}") from exc
        except Exception as exc:
            raise LLMOutputError(f"调用 DeepSeek 失败：{_friendly_llm_error(exc)}") from exc

    # -------------------------------------------------------- 结果 → 版式与图表
    def _analyze(
        self,
        question: str,
        plan: SQLPlan,
        query: QueryResult,
        clarify_text: str,
    ) -> AnalysisPlan:
        preview = query.rows[:ROW_PREVIEW_LIMIT]
        truncated_note = ""
        if query.truncated:
            truncated_note = (
                f"（结果已按上限截断，仅返回前 {len(preview)} 行，结论需说明仅基于当前抽样行）"
            )

        data_json = json.dumps(preview, ensure_ascii=False, default=str)
        try:
            return self.analysis_chain.invoke(
                {
                    "question": f"{question}\n\n澄清记录：{clarify_text}",
                    "sql": plan.sql,
                    "columns": "、".join(query.columns),
                    "row_count": query.row_count,
                    "truncated_note": truncated_note,
                    "data_json": data_json,
                    "format_instructions": self.analysis_format_instructions,
                }
            )
        except Exception as exc:
            raise LLMOutputError(f"大模型生成分析结论失败：{exc}") from exc


def _format_clarifications(turns: Sequence[ClarifyTurn]) -> str:
    if not turns:
        return "（无澄清记录，这是第一次提问）"
    lines = ["用户在此前已经回答过以下澄清问题，请直接按其口径执行："]
    for index, turn in enumerate(turns, start=1):
        lines.append(f"{index}. 问：{turn.question} 答：{turn.answer}")
    return "\n".join(lines)


def run_agent(
    question: str,
    max_rows: int | None = None,
    clarifications: Sequence[ClarifyTurn] | None = None,
) -> AgentResult | ClarifyRequest:
    """供接口层调用的便捷入口（每次请求构造轻量 Agent 对象，LLM 实例被复用）。"""
    return ReportAgent().ask(question, max_rows=max_rows, clarifications=clarifications)
