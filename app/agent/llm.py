"""DeepSeek 大模型工厂（LangChain ChatDeepSeek）。"""

from __future__ import annotations

from functools import lru_cache

from langchain_core.language_models import BaseChatModel
from langchain_deepseek import ChatDeepSeek

from ..config import get_settings
from ..errors import MissingAPIKeyError


@lru_cache
def get_llm() -> BaseChatModel:
    """创建并缓存 DeepSeek 对话模型；未配置 Key 时抛出可读错误。"""
    settings = get_settings()
    if not settings.deepseek_api_key or settings.deepseek_api_key.startswith("sk-xxx"):
        raise MissingAPIKeyError(
            "未配置 DEEPSEEK_API_KEY，请复制 .env.example 为 .env 并填入真实 Key"
        )

    kwargs = {
        "model": settings.deepseek_model,
        "temperature": settings.deepseek_temperature,
        "timeout": settings.deepseek_timeout,
        "max_retries": 2,
        "api_key": settings.deepseek_api_key,
    }
    if settings.deepseek_base_url:
        kwargs["api_base"] = settings.deepseek_base_url

    try:
        return ChatDeepSeek(**kwargs)
    except TypeError:
        kwargs.pop("api_base", None)
        kwargs["deepseek_api_base"] = settings.deepseek_base_url
        return ChatDeepSeek(**kwargs)
