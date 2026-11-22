import json
import os
from pathlib import Path
import re
from typing import List, Optional, Protocol
import urllib.error
import urllib.request

from poem_reciter.models import LineAnalysis, Poem

DEFAULT_KIMI_BASE_URL = "https://api.moonshot.cn/v1"
DEFAULT_KIMI_MODEL = "kimi-k3.1-pro-highspeed"

_CODE_FENCE_RE = re.compile(r"^```(?:json)?\s*|\s*```$", re.IGNORECASE)


class AnalysisError(Exception):
    """Base error for poem analysis generation."""


class AnalysisConfigError(AnalysisError):
    """Raised when required LLM credentials or configuration are missing."""


class AnalysisUpstreamError(AnalysisError):
    """Raised when the upstream LLM API call or response parsing fails."""


def load_dotenv_if_present(dotenv_path: Optional[str | Path] = None) -> None:
    """Load simple KEY=VALUE pairs from .env into os.environ without external dependencies."""
    path = Path(dotenv_path) if dotenv_path is not None else Path(__file__).resolve().parent.parent / ".env"
    if not path.is_file():
        return
    try:
        for raw_line in path.read_text(encoding="utf-8").splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            if line.startswith("export "):
                line = line[len("export ") :].strip()
            key, value = line.split("=", 1)
            key = key.strip()
            value = value.strip()
            if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
                value = value[1:-1]
            if key:
                os.environ.setdefault(key, value)
    except OSError:
        return


class PoemAnalyzer(Protocol):
    """Protocol for generating structured line-by-line poem analysis."""

    def analyze(self, poem: Poem) -> tuple[str, List[LineAnalysis], str]:
        """Return (overall_arc, line_analyses, model_name)."""
        ...


class KimiPoemAnalyzer:
    """Generates structured poem interpretations via Kimi API (platform.kimi.com)."""

    def __init__(
        self,
        api_key: Optional[str] = None,
        base_url: Optional[str] = None,
        model: Optional[str] = None,
        timeout_seconds: float = 30.0,
    ) -> None:
        self._explicit_api_key = api_key
        self._explicit_base_url = base_url
        self._explicit_model = model
        self.timeout_seconds = timeout_seconds

    def _resolve_config(self) -> tuple[str, str, str]:
        load_dotenv_if_present()
        api_key = (
            self._explicit_api_key
            or os.environ.get("KIMI_API_KEY")
            or os.environ.get("MOONSHOT_API_KEY")
            or ""
        ).strip()
        if not api_key:
            raise AnalysisConfigError(
                "未配置 KIMI_API_KEY。请在环境变量或项目根目录 .env 文件中设置 KIMI_API_KEY（来自 platform.kimi.com）。"
            )

        base_url = (
            self._explicit_base_url
            or os.environ.get("KIMI_BASE_URL")
            or DEFAULT_KIMI_BASE_URL
        ).strip().rstrip("/")
        model = (
            self._explicit_model
            or os.environ.get("KIMI_MODEL")
            or DEFAULT_KIMI_MODEL
        ).strip()
        return api_key, base_url, model

    @staticmethod
    def _build_messages(poem: Poem) -> List[dict]:
        numbered_lines = "\n".join(
            f"{idx}. {line}" for idx, line in enumerate(poem.lines, start=1)
        )
        system_prompt = (
            "你是一位精通中国古典诗词训诂、章法与记忆法的导师。"
            "你的任务是帮助背诵者通过理解画面脉络与炼字逻辑来轻松记住整首诗词，告别死记硬背。"
            "请严格只输出合法的 JSON 对象，不要输出任何额外说明文字。"
        )
        user_prompt = (
            f"请对以下诗词进行逐句剖析解读（共 {len(poem.lines)} 句）：\n"
            f"标题与作者：{poem.header}\n"
            f"分句原文：\n{numbered_lines}\n\n"
            "请严格按照如下 JSON 对象结构输出（lines 数组长度必须与分句原文句数完全一致，按顺序一一对应）：\n"
            "{\n"
            '  "overall_arc": "用2~3句话概括全诗创作背景与行文脉络（如起承转合、空间/时间推移或上下阕转换线索），给出整体背诵抓手",\n'
            '  "lines": [\n'
            "    {\n"
            '      "line_number": 1,\n'
            '      "meaning": "用简练生动的白话描绘本句的具体画面、动作或句意",\n'
            '      "memory_anchor": "点出本句的记忆锚点（如核心炼字为何妙、意象对比、与上下句的对仗/因果承接、易错字提醒或韵脚提示）"\n'
            "    }\n"
            "  ]\n"
            "}"
        )
        return [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ]

    def _post_chat_completions(self, url: str, api_key: str, payload: dict) -> dict:
        body_bytes = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        headers = {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {api_key}",
        }
        if payload.get("stream"):
            headers["Accept"] = "text/event-stream"

        req = urllib.request.Request(
            url=url,
            data=body_bytes,
            headers=headers,
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=self.timeout_seconds) as resp:
                if not payload.get("stream"):
                    raw_resp = resp.read().decode("utf-8")
                    try:
                        return json.loads(raw_resp)
                    except json.JSONDecodeError as exc:
                        raise AnalysisUpstreamError("Kimi API 返回了非 JSON 响应。") from exc

                return self._consume_sse_stream(resp, str(payload.get("model") or ""))
        except urllib.error.HTTPError as exc:
            detail = ""
            try:
                detail = exc.read().decode("utf-8", errors="replace")
            except Exception:
                detail = str(exc)
            raise AnalysisUpstreamError(f"Kimi API HTTP {exc.code}: {detail}") from exc
        except urllib.error.URLError as exc:
            reason = getattr(exc, "reason", exc)
            if isinstance(reason, TimeoutError) or "timed out" in str(reason).lower():
                raise AnalysisUpstreamError("请求 Kimi API 读取超时，请稍后重试。") from exc
            raise AnalysisUpstreamError(f"无法连接 Kimi API：{reason}") from exc
        except TimeoutError as exc:
            raise AnalysisUpstreamError("请求 Kimi API 读取超时，请稍后重试。") from exc
        except OSError as exc:
            if "timed out" in str(exc).lower():
                raise AnalysisUpstreamError("请求 Kimi API 读取超时，请稍后重试。") from exc
            raise AnalysisUpstreamError(f"Kimi API 网络读取异常：{exc}") from exc

    @staticmethod
    def _consume_sse_stream(resp, fallback_model: str) -> dict:
        content_parts: List[str] = []
        plain_lines: List[str] = []
        saw_sse_data = False
        actual_model = fallback_model
        finish_reason: Optional[str] = None

        for raw_line in resp:
            line = raw_line.decode("utf-8", errors="replace").strip()
            if not line or line.startswith(":"):
                continue

            if line.startswith("data:"):
                saw_sse_data = True
                data_str = line[len("data:") :].strip()
                if data_str == "[DONE]":
                    break
                try:
                    chunk = json.loads(data_str)
                except json.JSONDecodeError as exc:
                    raise AnalysisUpstreamError("Kimi SSE 数据分片解析失败。") from exc

                if isinstance(chunk.get("model"), str) and chunk["model"]:
                    actual_model = chunk["model"]

                choices = chunk.get("choices")
                if isinstance(choices, list) and choices:
                    choice0 = choices[0] if isinstance(choices[0], dict) else {}
                    delta = choice0.get("delta")
                    if isinstance(delta, dict):
                        piece = delta.get("content")
                        if isinstance(piece, str) and piece:
                            content_parts.append(piece)
                    elif isinstance(choice0.get("message"), dict):
                        piece = choice0["message"].get("content")
                        if isinstance(piece, str) and piece:
                            content_parts.append(piece)

                    if choice0.get("finish_reason"):
                        finish_reason = str(choice0["finish_reason"])
            elif not saw_sse_data:
                plain_lines.append(line)

        if not saw_sse_data and plain_lines:
            try:
                return json.loads("\n".join(plain_lines))
            except json.JSONDecodeError as exc:
                raise AnalysisUpstreamError("Kimi API 返回了非 JSON 响应。") from exc

        if finish_reason == "length":
            raise AnalysisUpstreamError("Kimi 输出因长度限制被截断。")

        return {
            "model": actual_model,
            "choices": [
                {
                    "message": {"content": "".join(content_parts)},
                    "finish_reason": finish_reason,
                }
            ],
        }

    def analyze(self, poem: Poem) -> tuple[str, List[LineAnalysis], str]:
        api_key, base_url, model = self._resolve_config()
        endpoint = f"{base_url}/chat/completions"

        payload: dict = {
            "model": model,
            "messages": self._build_messages(poem),
            "response_format": {"type": "json_object"},
            "stream": True,
        }
        if model.startswith("kimi-k3"):
            payload["reasoning_effort"] = "low"

        try:
            resp_data = self._post_chat_completions(endpoint, api_key, payload)
        except AnalysisUpstreamError as exc:
            if "reasoning_effort" in payload and "reasoning_effort" in str(exc):
                 fallback_payload = {k: v for k, v in payload.items() if k != "reasoning_effort"}
                 resp_data = self._post_chat_completions(endpoint, api_key, fallback_payload)
            else:
                raise

        try:
            content = resp_data["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError) as exc:
            raise AnalysisUpstreamError("Kimi API 响应格式异常，缺少 message.content。") from exc

        cleaned_content = _CODE_FENCE_RE.sub("", (content or "").strip()).strip()
        try:
            parsed = json.loads(cleaned_content)
        except json.JSONDecodeError as exc:
            raise AnalysisUpstreamError("模型返回的内容无法解析为有效 JSON。") from exc

        if not isinstance(parsed, dict):
            raise AnalysisUpstreamError("模型返回的 JSON 顶层结构不是对象。")

        overall_arc = str(parsed.get("overall_arc") or "").strip()
        raw_lines = parsed.get("lines")
        if not overall_arc or not isinstance(raw_lines, list):
            raise AnalysisUpstreamError("模型返回的剖析字段不完整。")

        by_line_num: dict[int, dict] = {}
        for idx, item in enumerate(raw_lines, start=1):
            if isinstance(item, dict):
                num = item.get("line_number")
                key_num = num if isinstance(num, int) and 1 <= num <= len(poem.lines) else idx
                by_line_num.setdefault(key_num, item)

        line_analyses: List[LineAnalysis] = []
        for idx, exp_line in enumerate(poem.lines, start=1):
            item = by_line_num.get(idx, {})
            meaning = str(item.get("meaning") or "").strip() or "（暂无本句释义）"
            memory_anchor = str(item.get("memory_anchor") or "").strip() or "（暂无记忆锚点）"
            line_analyses.append(
                LineAnalysis(
                    line_number=idx,
                    text=exp_line,
                    meaning=meaning,
                    memory_anchor=memory_anchor,
                )
            )

        actual_model = str(resp_data.get("model") or model)
        return overall_arc, line_analyses, actual_model
