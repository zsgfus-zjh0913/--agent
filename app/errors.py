"""通用异常定义。"""


class AgentError(Exception):
    """Agent 内部错误基类。"""


class MissingAPIKeyError(AgentError):
    """未配置 DeepSeek API Key。"""


class LLMOutputError(AgentError):
    """大模型返回内容无法解析。"""


class SQLGuardError(AgentError):
    """SQL 未通过只读安全校验。"""


class QueryExecutionError(AgentError):
    """SQL 在数据库执行失败。"""
