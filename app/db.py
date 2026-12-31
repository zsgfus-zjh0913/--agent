"""数据层：SQLite 连接、Schema 反射、只读 SQL 安全执行。

安全策略共三道：
1. 语句白名单：只允许单条 SELECT / WITH 查询；
2. 关键字黑名单：出现 DML/DDL/PRAGMA 等直接拒绝；
3. 数据库层只读：连接以 ``?mode=ro`` 打开并设置 ``PRAGMA query_only``。
"""

from __future__ import annotations

import re
import sqlite3
import time
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

from .config import get_settings
from .errors import QueryExecutionError, SQLGuardError

_FORBIDDEN_KEYWORDS = re.compile(
    r"\b("
    r"insert|update|delete|drop|alter|create|replace|truncate|attach|detach"
    r"|pragma|vacuum|reindex|begin|commit|rollback|savepoint|analyze"
    r")\b",
    re.IGNORECASE,
)


@dataclass
class QueryResult:
    columns: list[str]
    rows: list[dict]
    truncated: bool
    elapsed_ms: int

    @property
    def row_count(self) -> int:
        return len(self.rows)


@dataclass
class SchemaInfo:
    ddl: str
    tables: list[str] = field(default_factory=list)
    prompt_text: str = ""


def _mask_literals(sql: str) -> str:
    """把字符串字面量、引号标识符与注释替换为占位符，便于做语句级校验。"""
    out: list[str] = []
    i, n = 0, len(sql)
    while i < n:
        ch = sql[i]
        if ch in ("'", '"'):
            quote = ch
            j = i + 1
            while j < n:
                if sql[j] == quote:
                    if j + 1 < n and sql[j + 1] == quote:
                        j += 2
                        continue
                    break
                j += 1
            out.append("''" if quote == "'" else '""')
            i = j + 1
        elif ch == "[":
            j = sql.find("]", i)
            j = n - 1 if j == -1 else j
            out.append("[]")
            i = j + 1
        elif ch == "-" and i + 1 < n and sql[i + 1] == "-":
            j = sql.find("\n", i)
            out.append(" ")
            i = n if j == -1 else j
        elif ch == "/" and i + 1 < n and sql[i + 1] == "*":
            j = sql.find("*/", i + 2)
            out.append(" ")
            i = n if j == -1 else j + 2
        else:
            out.append(ch)
            i += 1
    return "".join(out)


def validate_select_sql(sql: str) -> str:
    """校验 SQL 只能是单条只读查询，返回去掉尾部封号的语句。"""
    text = (sql or "").strip()
    if not text:
        raise SQLGuardError("生成的 SQL 为空")
    if len(text) > 5000:
        raise SQLGuardError("生成的 SQL 过长")

    masked = _mask_literals(text)
    statements = [seg.strip() for seg in masked.split(";") if seg.strip()]
    if len(statements) > 1:
        raise SQLGuardError("只允许执行单条 SQL 语句")
    if not statements:
        raise SQLGuardError("生成的 SQL 为空")

    head = statements[0].lower()
    if not (head.startswith("select") or head.startswith("with")):
        raise SQLGuardError("只允许 SELECT / WITH 查询")

    hit = _FORBIDDEN_KEYWORDS.search(masked)
    if hit:
        raise SQLGuardError(f"SQL 包含被禁止的关键字：{hit.group(1).upper()}")

    return text.rstrip().rstrip(";")


def active_db_file() -> Path:
    """当前生效的库：用户上传的数据集优先，否则用演示库。"""
    from .datasets import active_dataset

    dataset = active_dataset()
    return Path(dataset["path"]) if dataset else get_settings().db_file


def get_connection() -> sqlite3.Connection:
    """以只读方式打开数据库。"""
    db_file: Path = active_db_file()
    if not db_file.exists():
        raise QueryExecutionError(
            f"数据库不存在：{db_file}，请先执行 python scripts/seed_data.py 生成演示数据"
        )
    uri = f"file:{db_file.as_posix()}?mode=ro"
    try:
        conn = sqlite3.connect(uri, uri=True, timeout=10)
    except sqlite3.Error:
        conn = sqlite3.connect(str(db_file), timeout=10)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA query_only = ON")
    return conn


def execute_query(sql: str, max_rows: int | None = None) -> QueryResult:
    """执行查询并返回结构化结果（最多返回 max_rows 行）。"""
    safe_sql = validate_select_sql(sql)
    limit = max_rows or get_settings().max_rows
    timeout = max(0, get_settings().sql_timeout_seconds)
    started = time.perf_counter()
    conn = get_connection()
    try:
        if timeout:
            deadline = time.monotonic() + timeout
            conn.set_progress_handler(
                lambda: 1 if time.monotonic() > deadline else 0, 2000
            )
        try:
            cursor = conn.execute(safe_sql)
            columns = [desc[0] for desc in cursor.description or []]
            raw_rows = cursor.fetchmany(limit + 1)
        except sqlite3.OperationalError as exc:
            if "interrupt" in str(exc).lower():
                raise QueryExecutionError(
                    f"查询超时（超过 {timeout} 秒），请缩小时间范围或增加筛选条件"
                ) from exc
            raise
    except sqlite3.Error as exc:
        raise QueryExecutionError(f"SQL 执行失败：{exc}") from exc
    finally:
        conn.close()

    truncated = len(raw_rows) > limit
    rows: list[dict] = []
    for raw in raw_rows[:limit]:
        rows.append({col: _normalize_value(raw[col]) for col in columns})

    return QueryResult(
        columns=columns,
        rows=rows,
        truncated=truncated,
        elapsed_ms=int((time.perf_counter() - started) * 1000),
    )


def _normalize_value(value):
    if isinstance(value, bytes):
        return f"<{len(value)} bytes>"
    if isinstance(value, float):
        return round(value, 4)
    return value


def _db_mtime() -> float:
    db_file = active_db_file()
    return db_file.stat().st_mtime if db_file.exists() else 0.0


@lru_cache(maxsize=4)
def _describe_schema_cached(_path: str, _mtime: float) -> SchemaInfo:
    conn = get_connection()
    try:
        objects = conn.execute(
            "SELECT type, name, sql FROM sqlite_master "
            "WHERE type IN ('table', 'view') AND name NOT LIKE 'sqlite_%' "
            "ORDER BY CASE type WHEN 'table' THEN 0 ELSE 1 END, name"
        ).fetchall()

        tables = [row["name"] for row in objects if row["type"] == "table"]
        ddl_parts: list[str] = []
        counts: list[str] = []
        for row in objects:
            ddl = (row["sql"] or "").strip()
            if row["type"] == "table":
                total = conn.execute(f'SELECT COUNT(*) AS c FROM "{row["name"]}"').fetchone()["c"]
                counts.append(f"- {row['name']}：{total} 行")
                ddl_parts.append(f"-- {row['name']}（{total} 行）\n{ddl};")
            else:
                ddl_parts.append(f"-- 视图 {row['name']}\n{ddl};")

        facts = _data_facts(conn, tables)
        prompt_text = (
            "【数据库结构（SQLite）】\n"
            + "\n\n".join(ddl_parts)
            + "\n\n【数据规模】\n"
            + "\n".join(counts)
            + ("\n\n【数据概况】\n" + "\n".join(facts) if facts else "")
        )
        return SchemaInfo(ddl="\n\n".join(ddl_parts), tables=tables, prompt_text=prompt_text)
    finally:
        conn.close()


def _data_facts(conn: sqlite3.Connection, tables: list[str]) -> list[str]:
    """抽取少量枚举值与时间范围，帮助模型理解数据口径。"""
    facts: list[str] = []
    try:
        if "visits" in tables:
            row = conn.execute(
                "SELECT MIN(visit_date) AS a, MAX(visit_date) AS b FROM visits"
            ).fetchone()
            if row and row["a"]:
                facts.append(f"- 访店记录日期范围：{row['a']} ~ {row['b']}")
            types = [r[0] for r in conn.execute("SELECT DISTINCT visit_type FROM visits").fetchall()]
            if types:
                facts.append("- visit_type 取值：" + "、".join(types))
            statuses = [r[0] for r in conn.execute("SELECT DISTINCT status FROM visits").fetchall()]
            if statuses:
                facts.append("- status 取值：" + "、".join(statuses))
        if "sales_monthly" in tables:
            row = conn.execute(
                "SELECT MIN(month) AS a, MAX(month) AS b FROM sales_monthly"
            ).fetchone()
            if row and row["a"]:
                facts.append(f"- 月度销售覆盖月份：{row['a']} ~ {row['b']}")
        if "regions" in tables:
            names = [r[0] for r in conn.execute("SELECT name FROM regions ORDER BY id").fetchall()]
            if names:
                facts.append("- 区域：" + "、".join(names))
        if "stores" in tables:
            cities = [r[0] for r in conn.execute(
                "SELECT DISTINCT city FROM stores ORDER BY city"
            ).fetchall()]
            if cities:
                facts.append("- 门店所在城市：" + "、".join(cities))
    except sqlite3.Error:
        pass
    return facts


def describe_schema() -> SchemaInfo:
    """获取数据库 Schema 描述（带缓存，库文件或数据集切换后自动刷新）。"""
    return _describe_schema_cached(str(active_db_file()), _db_mtime())


def db_ready() -> bool:
    return active_db_file().exists()


def table_preview(table: str, limit: int = 5) -> QueryResult:
    if table not in describe_schema().tables:
        raise QueryExecutionError(f"表不存在：{table}")
    return execute_query(f'SELECT * FROM "{table}" LIMIT {int(limit)}', max_rows=int(limit))
