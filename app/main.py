"""FastAPI 入口：python -m app.main 或 uvicorn app.main:app --reload"""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from . import __version__
from .api.routes import router
from .config import PROJECT_ROOT, get_settings
from .db import db_ready
from .conversations import init_conversation_db
from .users import init_auth_db

logger = logging.getLogger("report-agent")


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = get_settings()
    if not db_ready():
        logger.warning("未找到数据库 %s，正在生成演示数据…", settings.db_file)
        from scripts.seed_data import build

        build()
    init_auth_db()
    init_conversation_db()
    if not settings.deepseek_api_key or settings.deepseek_api_key.startswith("sk-xxx"):
        logger.warning("未配置 DEEPSEEK_API_KEY：/api/ask 将返回 503，页面仍可正常打开")
    logger.info("报表 Agent 已启动，模型=%s，数据库=%s", settings.deepseek_model, settings.db_file)
    yield


settings = get_settings()

app = FastAPI(
    title=settings.app_title,
    description="自然语言 → SQL → 数据 → 大模型解读 → 图表看板",
    version=__version__,
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.middleware("http")
async def no_cache_for_ui(request, call_next):
    """页面与静态资源不缓存：改版后立刻生效，避免旧 JS 配新页面互相找不到元素。"""
    response = await call_next(request)
    path = request.url.path
    if path.startswith("/static/") or path in ("/", "/login", "/register"):
        response.headers["Cache-Control"] = "no-store, must-revalidate"
    return response

app.mount("/static", StaticFiles(directory=str(PROJECT_ROOT / "app" / "static")), name="static")
app.include_router(router)


if __name__ == "__main__":
    import uvicorn

    uvicorn.run("app.main:app", host="127.0.0.1", port=8000, reload=True)
