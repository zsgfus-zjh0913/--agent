"""端到端冒烟测试：用脚本化的假模型替代 DeepSeek，验证链路与接口可用。

运行：.venv\\Scripts\\python.exe tests/smoke_test.py
"""

from __future__ import annotations

import json
import os
import sqlite3
import sys
import tempfile
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

# 测试用独立的鉴权库，避免写入真实用户数据
AUTH_DB = Path(tempfile.gettempdir()) / "agent_smoke_auth.db"
os.environ["AUTH_DB_PATH"] = str(AUTH_DB)
if AUTH_DB.exists():
    AUTH_DB.unlink()

# 数据集清单与上传目录同样隔离，避免污染真实上传的数据
SMOKE_MANIFEST = Path(tempfile.gettempdir()) / "agent_smoke_dataset.json"
os.environ["DATASET_MANIFEST"] = str(SMOKE_MANIFEST)
os.environ["DATASET_DIR"] = str(Path(tempfile.gettempdir()) / "agent_smoke_uploads")
if SMOKE_MANIFEST.exists():
    SMOKE_MANIFEST.unlink()

from langchain_core.language_models.chat_models import BaseChatModel  # noqa: E402
from langchain_core.messages import AIMessage  # noqa: E402
from langchain_core.outputs import ChatGeneration, ChatResult  # noqa: E402
from pydantic import Field  # noqa: E402

SQL_JSON = {
    "reasoning": "按区域分组统计本月访店明细视图的记录数",
    "sql": (
        "SELECT region AS 区域, COUNT(*) AS 访店次数 "
        "FROM v_visit_detail "
        "WHERE strftime('%Y-%m', visit_date) = strftime('%Y-%m', 'now', 'localtime') "
        "GROUP BY region ORDER BY 访店次数 DESC"
    ),
}

ANALYSIS_JSON = {
    "title": "本月各区域访店次数",
    "summary_markdown": (
        "本月各区域访店次数已汇总，华东大区领先。\n\n"
        "- 共覆盖 6 个区域\n"
        "- 访店次数详见下方图表与明细\n"
        "- 数据口径：visits 关联 stores / regions"
    ),
    "chart": {
        "type": "bar",
        "title": "本月各区域访店次数",
        "x_field": "区域",
        "series": [{"name": "访店次数", "field": "访店次数"}],
        "stacked": False,
        "unit": "次",
    },
}


class ScriptedChatModel(BaseChatModel):
    """根据提示词内容返回固定的 JSON，模拟 DeepSeek 输出。"""

    calls: list[str] = Field(default_factory=list)

    @property
    def _llm_type(self) -> str:
        return "scripted-deepseek"

    def _generate(self, messages, stop=None, run_manager=None, **kwargs) -> ChatResult:
        system_text = str(messages[0].content)
        if "SQLite" in system_text:
            self.calls.append("sql")
            payload: Any = SQL_JSON
        else:
            self.calls.append("analysis")
            payload = ANALYSIS_JSON
        return ChatResult(
            generations=[ChatGeneration(message=AIMessage(content=json.dumps(payload, ensure_ascii=False)))]
        )


def check(condition: bool, message: str) -> None:
    if not condition:
        raise AssertionError(message)
    print(f"  [ok] {message}")


def test_sql_guard() -> None:
    print("\n== 只读 SQL 安全校验 ==")
    from app.db import validate_select_sql
    from app.errors import SQLGuardError

    assert validate_select_sql("SELECT * FROM visits;") == "SELECT * FROM visits"
    print("  [ok] 正常 SELECT 通过")

    bad_cases = [
        "DELETE FROM visits",
        "DROP TABLE visits",
        "SELECT * FROM visits; DROP TABLE visits",
        "PRAGMA table_info(visits)",
        "UPDATE visits SET score = 100",
    ]
    for sql in bad_cases:
        try:
            validate_select_sql(sql)
        except SQLGuardError:
            continue
        raise AssertionError(f"未拦截危险 SQL：{sql}")
    print("  [ok] 5 类写操作 / 多语句 / PRAGMA 全部被拦截")


def test_agent_chain() -> None:
    print("\n== Agent 链路（NL → SQL → 数据 → 结论 + 图表）==")
    import app.agent.reporter as reporter_module

    fake = ScriptedChatModel()
    original = reporter_module.get_llm
    reporter_module.get_llm = lambda: fake
    try:
        result = reporter_module.ReportAgent().ask("统计这个月各个区域的访店数量")
    finally:
        reporter_module.get_llm = original

    check(result.result.row_count > 0, f"取到数据：{result.result.row_count} 行")
    check("区域" in result.result.columns, "结果包含维度列：区域")
    check(result.chart is not None and result.chart.type == "bar", "模型选择了柱状图")
    check(result.chart_option is not None, "生成了 ECharts option")
    check(
        len(result.chart_option["series"][0]["data"]) == result.result.row_count,
        "图表数据点数量与结果行数一致",
    )

    from app.render import to_markdown

    markdown = to_markdown(result)
    check(markdown.startswith("# 本月各区域访店次数"), "Markdown 报表包含标题")
    check("```sql" in markdown and "| 区域 |" in markdown, "Markdown 包含 SQL 与数据表")

    # 图表兜底：模型给错字段时仍能根据列类型生成图表
    from app.agent.viz import build_chart_option
    from app.schemas import ChartSpec

    fallback = build_chart_option(
        ChartSpec(type="bar", title="t", x_field="不存在的列", series=[]),
        result.result.columns,
        result.result.rows,
    )
    check(fallback is not None and fallback["xAxis"]["data"], "字段异常时自动回退到合理维度")

    print(f"  示例 SQL：{result.sql[:70]}…")
    return result


def test_clarify() -> None:
    print("\n== 需求模糊先澄清 ==")
    import app.agent.reporter as reporter_module

    class ClarifyChatModel(BaseChatModel):
        """始终返回澄清指令，模拟模型判定需求模糊。"""

        @property
        def _llm_type(self) -> str:
            return "clarify-deepseek"

        def _generate(self, messages, stop=None, run_manager=None, **kwargs) -> ChatResult:
            payload = {
                "reasoning": "缺少时间范围，无法确定取数口径",
                "need_clarify": True,
                "clarify_question": "你想看哪个时间范围的访店情况？",
                "clarify_options": ["本月", "近 30 天", "近 3 个月"],
                "assumptions": ["时间范围"],
                "sql": "",
            }
            return ChatResult(
                generations=[ChatGeneration(message=AIMessage(content=json.dumps(payload, ensure_ascii=False)))]
            )

    original = reporter_module.get_llm
    reporter_module.get_llm = lambda: ClarifyChatModel()
    try:
        outcome = reporter_module.ReportAgent().ask("最近访店情况")
    finally:
        reporter_module.get_llm = original

    check(isinstance(outcome, reporter_module.ClarifyRequest), "模糊问题直接返回澄清请求，不执行 SQL")
    check("时间范围" in outcome.clarify_question, "澄清问题指向缺失的关键信息")
    check(len(outcome.options) >= 2, "给出可直接点选的候选答案")


def test_api(result) -> None:
    print("\n== FastAPI 接口与登录鉴权 ==")
    from fastapi.testclient import TestClient

    import app.api.routes as routes
    from app.main import app

    test_phone = "13800001234"
    test_password = "agent12345"

    original = routes.run_agent
    routes.run_agent = lambda question, max_rows=None, clarifications=None: result
    try:
        with TestClient(app) as client:
            health = client.get("/api/health")
            check(health.status_code == 200 and health.json()["db_ready"], "GET /api/health 公开可访问")

            home = client.get("/", follow_redirects=False)
            check(
                home.status_code == 302 and home.headers["location"] == "/login",
                "未登录访问首页跳转登录页",
            )

            denied = client.post("/api/ask", json={"question": "统计各区域访店数量"})
            check(denied.status_code == 401, "未登录调用接口返回 401")

            login_page = client.get("/login")
            check(login_page.status_code == 200 and "登录" in login_page.text, "登录页可渲染")

            register_page = client.get("/register")
            check(register_page.status_code == 200 and "创建账号" in register_page.text, "注册页可渲染")

            bad_phone = client.post(
                "/api/register", json={"phone": "12345", "password": test_password, "confirm_password": test_password}
            )
            check(bad_phone.status_code == 400, "非法手机号被拒绝")

            mismatch = client.post(
                "/api/register",
                json={"phone": test_phone, "password": test_password, "confirm_password": "different123"},
            )
            check(mismatch.status_code == 400, "两次密码不一致被拒绝")

            created = client.post(
                "/api/register",
                json={"phone": test_phone, "password": test_password, "confirm_password": test_password},
            )
            check(created.status_code == 200 and created.json()["phone"] == "138****1234", "手机号注册成功并脱敏返回")

            duplicated = client.post(
                "/api/register",
                json={"phone": test_phone, "password": test_password, "confirm_password": test_password},
            )
            check(duplicated.status_code == 409, "重复手机号注册被拒绝")

            conn = sqlite3.connect(os.environ["AUTH_DB_PATH"])
            stored = conn.execute("SELECT password_hash FROM users WHERE phone = ?", (test_phone,)).fetchone()[0]
            conn.close()
            check(stored.startswith("pbkdf2_sha256$") and test_password not in stored, "密码以 PBKDF2 哈希入库，非明文")

            wrong = client.post("/api/login", json={"phone": test_phone, "password": "wrong-pass"})
            check(wrong.status_code == 401, "错误密码被拒绝")

            unknown = client.post("/api/login", json={"phone": "13900009999", "password": test_password})
            check(unknown.status_code == 401, "未注册手机号被拒绝")

            signed_in = client.post("/api/login", json={"phone": test_phone, "password": test_password})
            check(
                signed_in.status_code == 200 and "agent_session" in signed_in.cookies,
                "注册用户登录成功并下发会话 Cookie",
            )

            schema = client.get("/api/schema")
            check("visits" in schema.json()["tables"], "GET /api/schema")

            preview = client.get("/api/tables/visits?limit=3")
            check(preview.status_code == 200 and preview.json()["row_count"] == 3, "GET /api/tables/visits")

            home = client.get("/")
            check(home.status_code == 200 and "发送" in home.text and "chat" in home.text, "GET / 对话页可渲染")

            resp = client.post("/api/ask", json={"question": "统计这个月各个区域的访店数量"})
            body = resp.json()
            check(resp.status_code == 200 and body["chart_option"], "POST /api/ask 返回 JSON")
            check(body["sql"].upper().startswith("SELECT"), "返回中带可审计的 SQL")

            md = client.post("/api/ask", json={"question": "统计各区域访店数量", "format": "markdown"})
            check(md.status_code == 200 and md.headers["content-type"].startswith("text/markdown"), "Markdown 输出")
            check("## 执行 SQL" in md.text, "Markdown 内容结构完整")

            html = client.get("/api/dashboard", params={"question": "统计各区域访店数量"})
            check(html.status_code == 200 and "总结" not in html.text and "结论" in html.text, "GET /api/dashboard 返回 HTML 看板")
            check("echarts" in html.text, "HTML 看板内嵌图表脚本")

            bad = client.post("/api/ask", json={"question": "x"})
            check(bad.status_code == 422, "非法问题返回 422")

            from app.agent.reporter import ClarifyRequest

            routes.run_agent = lambda question, max_rows=None, clarifications=None: ClarifyRequest(
                question=question,
                clarify_question="你想看哪个时间范围？",
                options=["本月", "近 30 天", "近 3 个月"],
                missing=["时间范围"],
                elapsed_ms=8,
                model="test-model",
            )
            clarify_resp = client.post("/api/ask", json={"question": "最近访店情况"})
            clarify_body = clarify_resp.json()
            check(
                clarify_body["status"] == "clarify"
                and clarify_body["clarify"]["options"][0] == "本月",
                "模糊需求返回澄清结构而非看板",
            )
            routes.run_agent = lambda question, max_rows=None, clarifications=None: result

            csv_bytes = "区域,访店次数,评分\n华北,10,88.5\n华南,12,91.2\n".encode("utf-8")
            uploaded = client.post(
                "/api/upload",
                files={"file": ("upload_test.csv", csv_bytes, "text/csv")},
            )
            upload_body = uploaded.json()
            check(
                uploaded.status_code == 200
                and upload_body["dataset"]["rows"] == 2
                and upload_body["dataset"]["tables"] == ["upload_test"],
                "上传 CSV 生成数据集",
            )

            switched = client.get("/api/schema").json()
            check(switched["tables"] == ["upload_test"], "上传后 Schema 自动切换到新数据集")
            check("upload_test" in switched["ddl"], "新表结构进入提示词")

            reset = client.post("/api/dataset/reset")
            check(reset.status_code == 200, "恢复演示数据")
            restored = client.get("/api/schema").json()
            check("visits" in restored["tables"], "恢复后回到演示库 Schema")

            conv = client.post("/api/conversations").json()["conversation"]
            check(conv["id"] > 0 and conv["title"] == "新对话", "创建会话")

            client.post(
                "/api/ask",
                json={
                    "question": "本月各区域的访店数量",
                    "format": "json",
                    "conversation_id": conv["id"],
                },
            )
            listed = client.get("/api/conversations").json()["items"]
            check(
                any(item["id"] == conv["id"] and "访店" in item["title"] for item in listed),
                "提问后会话标题自动生成",
            )

            detail = client.get(f"/api/conversations/{conv['id']}").json()
            roles = [message["role"] for message in detail["messages"]]
            check(roles == ["user", "assistant"], "会话历史保存一轮问答")
            check(detail["messages"][1]["payload"]["status"] == "ok", "历史中保存完整看板数据")

            check(client.delete(f"/api/conversations/{conv['id']}").status_code == 200, "删除会话")
            check(
                client.get(f"/api/conversations/{conv['id']}").status_code == 404,
                "删除后会话不可访问",
            )

            # --- 安全响应头 ---
            headers = client.get("/").headers
            check(headers.get("X-Frame-Options") == "DENY", "响应头禁止页面被内嵌（X-Frame-Options）")
            check(
                "frame-ancestors 'none'" in (headers.get("Content-Security-Policy") or ""),
                "CSP 限制脚本来源与页面嵌套",
            )
            vendor = client.get("/static/vendor/purify.min.js")
            check(
                vendor.status_code == 200 and "DOMPurify" in vendor.text,
                "DOMPurify 本地托管，Markdown 输出可消毒",
            )

            # --- 审计留痕 ---
            audit_conn = sqlite3.connect(os.environ["AUTH_DB_PATH"])
            audit_rows = audit_conn.execute(
                "SELECT question, sql, row_count, status FROM query_log"
            ).fetchall()
            audit_conn.close()
            check(
                len(audit_rows) >= 4 and any(row[1] for row in audit_rows),
                "每次提问写入审计表并记录 SQL",
            )

            # --- 登录失败限流 ---
            from app import ratelimit

            ratelimit.reset()
            blocked = 0
            for _ in range(8):
                attempt = client.post(
                    "/api/login", json={"phone": test_phone, "password": "bad-password"}
                )
                if attempt.status_code == 429:
                    blocked = 429
                    break
            check(blocked == 429, "连续登录失败后触发限流（429）")
            ratelimit.reset()

            logout = client.post("/api/logout")
            check(logout.status_code == 200, "POST /api/logout 正常退出")
            after = client.post("/api/ask", json={"question": "统计各区域访店数量"})
            check(after.status_code == 401, "退出后接口再次拒绝")
    finally:
        routes.run_agent = original


def main() -> int:
    from app.db import db_ready, describe_schema

    print("== 数据准备 ==")
    if not db_ready():
        from scripts.seed_data import build

        build()
    info = describe_schema()
    print(f"  数据表：{', '.join(info.tables)}")

    test_sql_guard()
    result = test_agent_chain()
    test_clarify()
    test_api(result)
    print("\n全部检查通过 ✅")
    return 0


if __name__ == "__main__":
    sys.exit(main())
