"""抓取模块：HTTP 请求 → 元数据提取 → 正文摘要。

失败隔离：任何异常都返回 FetchResult(ok=False)，由调用方降级处理。
"""

from __future__ import annotations

import re
from dataclasses import dataclass

import httpx
from bs4 import BeautifulSoup

DEFAULT_TIMEOUT = 10.0
MAX_RESPONSE_BYTES = 5 * 1024 * 1024  # 5MB
MAX_CONTENT_CHARS = 5000  # 正文摘要上限（供全文搜索）

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/124.0 Safari/537.36 BookmarkManager/0.1"
)


@dataclass
class FetchResult:
    ok: bool
    title: str = ""
    description: str = ""
    content: str = ""
    error: str = ""


def _extract_metadata(html: str) -> tuple[str, str, str]:
    """从 HTML 提取 (title, description, 正文摘要)。"""
    soup = BeautifulSoup(html, "html.parser")

    title = ""
    if soup.title and soup.title.string:
        title = soup.title.string.strip()
    og_title = soup.find("meta", property="og:title")
    if og_title and og_title.get("content"):
        title = og_title["content"].strip() or title

    description = ""
    og_desc = soup.find("meta", property="og:description")
    if og_desc and og_desc.get("content"):
        description = og_desc["content"].strip()
    else:
        meta_desc = soup.find("meta", attrs={"name": "description"})
        if meta_desc and meta_desc.get("content"):
            description = meta_desc["content"].strip()

    # 正文摘要：去掉脚本/样式后拼接文本，压缩空白
    for tag in soup(["script", "style", "noscript", "header", "footer", "nav"]):
        tag.decompose()
    text = re.sub(r"\s+", " ", soup.get_text(" ", strip=True))
    content = text[:MAX_CONTENT_CHARS]

    return title, description, content


def fetch(url: str, timeout: float = DEFAULT_TIMEOUT, with_content: bool = True) -> FetchResult:
    """抓取 URL 并提取元数据。任何失败都不会抛异常。"""
    try:
        with httpx.Client(
            follow_redirects=True,
            timeout=timeout,
            headers={"User-Agent": USER_AGENT},
            max_redirects=5,
        ) as client:
            resp = client.get(url)
            resp.raise_for_status()
    except Exception as exc:  # 网络错误、超时、HTTP 错误状态
        return FetchResult(ok=False, error=str(exc))

    if len(resp.content) > MAX_RESPONSE_BYTES:
        return FetchResult(ok=False, error="response too large")

    content_type = resp.headers.get("content-type", "")
    if "html" not in content_type.lower():
        # 非 HTML 资源：只记录类型，不算失败
        return FetchResult(ok=True, title="", description=f"[{content_type}]")

    title, description, content = _extract_metadata(resp.text)
    if not with_content:
        content = ""
    return FetchResult(ok=True, title=title, description=description, content=content)
