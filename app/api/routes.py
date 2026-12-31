"""HTTP 接口层：注册、登录、问答、报表、HTML 看板、Schema 与示例。"""

from __future__ import annotations

import json
import time

from fastapi import APIRouter, Depends, File, HTTPException, Query, Request, UploadFile
from fastapi.responses import (
    HTMLResponse,
    JSONResponse,
    PlainTextResponse,
    RedirectResponse,
    Response,
)
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel, Field

from .. import __version__, audit, ratelimit
from ..agent.reporter import ClarifyRequest, run_agent
from ..auth import COOKIE_NAME, create_token, current_user, require_user
from ..config import PROJECT_ROOT, get_settings
from ..conversations import (
    append_message,
    create_conversation,
    delete_conversation,
    ensure_title,
    get_conversation,
    list_conversations,
    list_messages,
)
from ..datasets import DatasetError, active_dataset, reset_dataset, save_dataset
from ..db import active_db_file, db_ready, describe_schema, table_preview
from ..errors import (
    AgentError,
    LLMOutputError,
    MissingAPIKeyError,
    QueryExecutionError,
    SQLGuardError,
)
from ..render import dashboard_context, result_to_dict, to_markdown
from ..schemas import AskRequest, AskResponse, ClarifyInfo, ClarifyTurn
from ..users import (
    UserError,
    UserExistsError,
    authenticate,
    create_user,
    mask_phone,
    validate_phone,
)

templates = Jinja2Templates(directory=str(PROJECT_ROOT / "app" / "templates"))


def _asset_version() -> str:
    """用静态资源最新修改时间做版本号，改版后浏览器必然重新拉取。"""
    static_dir = PROJECT_ROOT / "app" / "static"
    try:
        latest = max(p.stat().st_mtime for p in static_dir.glob("*") if p.is_file())
    except (OSError, ValueError):
        latest = 0.0
    return str(int(latest))


templates.env.globals["asset_version"] = _asset_version()
# 每次渲染现算版本号：改前端文件后无需重启即可失效浏览器缓存
templates.context_processors.append(lambda request: {"asset_version": _asset_version()})
router = APIRouter()

EXAMPLE_QUESTIONS = [
    "统计这个月各个区域的访店数量",
    "本月各访店类型的次数和占比",
    "近三个月各区域的平均访店评分，按评分从高到低排序",
    "列出待跟进访店记录最多的 5 家门店及店长",
    "最近 30 天各城市的访店次数和发现问题总数",
    "华东大区最近 6 个月的访店次数趋势",
    "本月各大区营业额（万元）与访店次数对比",
    "找出评分最低的 5 次访店记录",
]


def load_examples() -> list[str]:
    """优先使用 data/examples.json（接入真实数据后可按字段定制）。"""
    path = PROJECT_ROOT / "data" / "examples.json"
    if path.exists():
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(data, list) and data and all(isinstance(item, str) for item in data):
                return data
        except (OSError, json.JSONDecodeError):
            pass
    return EXAMPLE_QUESTIONS


def _clarify_payload(question: str, outcome: ClarifyRequest) -> dict:
    return AskResponse(
        status="clarify",
        question=question,
        clarify=ClarifyInfo(
            question=outcome.clarify_question,
            options=outcome.options,
            missing=outcome.missing,
        ),
        elapsed_ms=outcome.elapsed_ms,
        model=outcome.model,
    ).model_dump()


def _run(
    question: str,
    fmt: str,
    max_rows: int | None,
    clarifications: list[ClarifyTurn] | None = None,
) -> tuple[dict, Response]:
    try:
        result = run_agent(question, max_rows=max_rows, clarifications=clarifications)
    except MissingAPIKeyError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except LLMOutputError as exc:
        message = str(exc)
        service_down = any(word in message for word in ("余额不足", "API Key 无效", "过于频繁", "超时"))
        raise HTTPException(status_code=503 if service_down else 422, detail=message) from exc
    except (SQLGuardError, QueryExecutionError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except AgentError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc

    if isinstance(result, ClarifyRequest):
        payload = _clarify_payload(question, result)
        return payload, JSONResponse(payload)

    payload = result_to_dict(result)
    if fmt == "markdown":
        return payload, PlainTextResponse(
            to_markdown(result), media_type="text/markdown; charset=utf-8"
        )
    if fmt == "html":
        html = templates.get_template("dashboard.html").render(**dashboard_context(result))
        return payload, HTMLResponse(html)
    return payload, AskResponse(**payload)


def _audited_run(
    claims: dict,
    question: str,
    fmt: str,
    max_rows: int | None,
    clarifications: list[ClarifyTurn] | None = None,
) -> tuple[dict, Response]:
    """配额校验 + 审计留痕后执行一次问答。"""
    settings = get_settings()
    user_id = int(claims["uid"])
    phone = str(claims.get("phone", ""))
    if settings.daily_ask_limit > 0 and audit.count_today(user_id) >= settings.daily_ask_limit:
        raise HTTPException(
            status_code=429,
            detail=f"今日提问次数已达上限（{settings.daily_ask_limit} 次），请明天再试",
        )

    started = time.perf_counter()
    try:
        payload, response = _run(question, fmt, max_rows, clarifications)
    except HTTPException as exc:
        audit.record(
            user_id=user_id,
            phone=phone,
            question=question,
            elapsed_ms=int((time.perf_counter() - started) * 1000),
            status=f"error:{exc.status_code}",
        )
        raise

    audit.record(
        user_id=user_id,
        phone=phone,
        question=question,
        sql=str(payload.get("sql") or ""),
        row_count=int(payload.get("row_count") or 0),
        elapsed_ms=int(payload.get("elapsed_ms") or 0),
        status=str(payload.get("status") or "ok"),
    )
    return payload, response


class LoginRequest(BaseModel):
    phone: str = Field(min_length=1, max_length=20, description="手机号")
    password: str = Field(min_length=1, max_length=64, description="密码")


class RegisterRequest(LoginRequest):
    confirm_password: str = Field(min_length=1, max_length=64, description="确认密码")


def _auth_page(request: Request, template: str, context: dict) -> Response:
    settings = get_settings()
    return templates.TemplateResponse(
        request,
        template,
        {
            "app_title": settings.app_title,
            "model": settings.deepseek_model,
            "db_ready": db_ready(),
            "has_key": bool(settings.deepseek_api_key)
            and not settings.deepseek_api_key.startswith("sk-xxx"),
            **context,
        },
    )


@router.get("/login", response_class=HTMLResponse)
def login_page(request: Request) -> Response:
    if current_user(request):
        return RedirectResponse("/", status_code=302)
    return _auth_page(request, "login.html", {"registered": request.query_params.get("registered") == "1"})


@router.get("/register", response_class=HTMLResponse)
def register_page(request: Request) -> Response:
    if current_user(request):
        return RedirectResponse("/", status_code=302)
    return _auth_page(request, "register.html", {})


@router.post("/api/register")
def register(payload: RegisterRequest) -> Response:
    try:
        phone = validate_phone(payload.phone)
        if payload.password != payload.confirm_password:
            raise UserError("两次输入的密码不一致")
        create_user(phone, payload.password)
    except UserExistsError as exc:
        return JSONResponse({"detail": str(exc)}, status_code=409)
    except UserError as exc:
        return JSONResponse({"detail": str(exc)}, status_code=400)
    return JSONResponse({"ok": True, "redirect": "/login?registered=1", "phone": mask_phone(phone)})


@router.post("/api/login")
def login(payload: LoginRequest, request: Request) -> Response:
    try:
        phone = validate_phone(payload.phone)
    except UserError as exc:
        return JSONResponse({"detail": str(exc)}, status_code=400)

    settings = get_settings()
    client = request.client.host if request.client else "unknown"
    keys = (f"ip:{client}", f"phone:{phone}")
    window = max(1, settings.login_window_minutes) * 60
    for key in keys:
        wait = ratelimit.blocked_seconds(key, settings.login_max_failures, window)
        if wait:
            return JSONResponse(
                {"detail": f"登录失败次数过多，请 {wait} 秒后再试"}, status_code=429
            )

    user = authenticate(phone, payload.password)
    if not user:
        for key in keys:
            ratelimit.record_failure(key, window)
        return JSONResponse({"detail": "手机号或密码不正确"}, status_code=401)

    for key in keys:
        ratelimit.clear(key)

    response = JSONResponse(
        {"ok": True, "redirect": "/", "phone": mask_phone(user["phone"])}
    )
    response.set_cookie(
        COOKIE_NAME,
        create_token(user_id=user["id"], phone=user["phone"]),
        httponly=True,
        samesite="lax",
        secure=settings.secure_cookie,
        max_age=max(1, settings.session_ttl_hours) * 3600,
        path="/",
    )
    return response


@router.post("/api/logout")
def logout() -> Response:
    response = JSONResponse({"ok": True, "redirect": "/login"})
    response.delete_cookie(COOKIE_NAME, path="/")
    return response


@router.get("/", response_class=HTMLResponse)
def index(request: Request) -> Response:
    claims = current_user(request)
    if not claims:
        return RedirectResponse("/login", status_code=302)
    settings = get_settings()
    return templates.TemplateResponse(
        request,
        "index.html",
        {
            "app_title": settings.app_title,
            "model": settings.deepseek_model,
            "examples": load_examples(),
            "db_ready": db_ready(),
            "db_path": str(active_db_file()),
            "dataset": active_dataset(),
            "has_key": bool(settings.deepseek_api_key)
            and not settings.deepseek_api_key.startswith("sk-xxx"),
            "user": mask_phone(claims["phone"]),
        },
    )


@router.get("/api/health")
def health() -> dict:
    settings = get_settings()
    tables: list[str] = []
    if db_ready():
        try:
            tables = describe_schema().tables
        except Exception:  # pragma: no cover - 仅用于健康检查
            tables = []
    return {
        "status": "ok",
        "version": __version__,
        "model": settings.deepseek_model,
        "db": str(active_db_file()),
        "dataset": (active_dataset() or {}).get("name"),
        "db_ready": db_ready(),
        "tables": tables,
        "has_key": bool(settings.deepseek_api_key)
        and not settings.deepseek_api_key.startswith("sk-xxx"),
    }


@router.get("/api/dataset")
def dataset_info(claims: dict = Depends(require_user)) -> dict:
    return {"active": active_dataset()}


@router.post("/api/upload")
async def upload_dataset(
    file: UploadFile = File(...),
    claims: dict = Depends(require_user),
) -> Response:
    content = await file.read()
    try:
        manifest = save_dataset(file.filename or "data.csv", content)
    except DatasetError as exc:
        return JSONResponse({"detail": str(exc)}, status_code=400)
    return JSONResponse({"ok": True, "dataset": manifest})


@router.post("/api/dataset/reset")
def dataset_reset(claims: dict = Depends(require_user)) -> dict:
    reset_dataset()
    return {"ok": True}


@router.get("/api/me")
def me(claims: dict = Depends(require_user)) -> dict:
    return {"phone": mask_phone(claims["phone"])}


@router.get("/api/examples")
def examples(claims: dict = Depends(require_user)) -> dict:
    return {"examples": load_examples()}


@router.get("/api/schema")
def schema(claims: dict = Depends(require_user)) -> dict:
    info = describe_schema()
    return {"tables": info.tables, "ddl": info.ddl}


@router.get("/api/tables/{table}")
def preview(
    table: str,
    limit: int = Query(default=5, ge=1, le=50),
    claims: dict = Depends(require_user),
) -> dict:
    try:
        result = table_preview(table, limit)
    except QueryExecutionError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return {
        "table": table,
        "columns": result.columns,
        "rows": result.rows,
        "row_count": result.row_count,
    }


def _persist_exchange(
    conversation_id: int,
    user_id: int,
    question: str,
    payload: dict,
    clarifications: list[ClarifyTurn],
) -> None:
    if not get_conversation(conversation_id, user_id):
        return
    # 澄清轮次里用户输入的是「补充答案」，历史中应显示这句而不是重复原问题
    user_text = clarifications[-1].answer if clarifications else question
    append_message(conversation_id, "user", {"status": "user", "question": user_text})
    append_message(conversation_id, "assistant", payload)
    ensure_title(conversation_id, question)


@router.post("/api/ask", response_model=AskResponse)
def ask(request: AskRequest, claims: dict = Depends(require_user)) -> Response:
    payload, response = _audited_run(
        claims, request.question, request.format, request.max_rows, request.clarifications
    )
    if request.conversation_id:
        _persist_exchange(
            request.conversation_id,
            int(claims["uid"]),
            request.question,
            payload,
            request.clarifications,
        )
    return response


@router.get("/api/ask", response_model=AskResponse)
def ask_get(
    question: str = Query(min_length=2, max_length=500),
    format: str = Query(default="json", pattern="^(json|markdown|html)$"),
    max_rows: int | None = Query(default=None, ge=1, le=5000),
    claims: dict = Depends(require_user),
) -> Response:
    """便于浏览器直接访问 / 分享链接的 GET 版本。"""
    return _audited_run(claims, question, format, max_rows)[1]


@router.get("/api/dashboard", response_class=HTMLResponse)
def dashboard(
    question: str = Query(min_length=2, max_length=500),
    max_rows: int | None = Query(default=None, ge=1, le=5000),
    claims: dict = Depends(require_user),
) -> Response:
    """一句话直接返回可保存分享的独立 HTML 看板。"""
    return _audited_run(claims, question, "html", max_rows)[1]


@router.get("/api/conversations")
def conversations(claims: dict = Depends(require_user)) -> dict:
    return {"items": list_conversations(int(claims["uid"]))}


@router.post("/api/conversations")
def new_conversation(claims: dict = Depends(require_user)) -> dict:
    conversation = create_conversation(int(claims["uid"]))
    return {"conversation": conversation}


@router.get("/api/conversations/{conversation_id}")
def conversation_detail(
    conversation_id: int, claims: dict = Depends(require_user)
) -> Response:
    conversation = get_conversation(conversation_id, int(claims["uid"]))
    if not conversation:
        raise HTTPException(status_code=404, detail="会话不存在")
    return JSONResponse(
        {
            "conversation": conversation,
            "messages": list_messages(conversation_id),
        }
    )


@router.delete("/api/conversations/{conversation_id}")
def remove_conversation(
    conversation_id: int, claims: dict = Depends(require_user)
) -> dict:
    deleted = delete_conversation(conversation_id, int(claims["uid"]))
    if not deleted:
        raise HTTPException(status_code=404, detail="会话不存在")
    return {"ok": True}
