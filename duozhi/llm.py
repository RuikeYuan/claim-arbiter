"""
大模型客户端：OpenAI 兼容接口（DeepSeek / 通义 / 硅基流动 / Anthropic 兼容端点均可）

环境变量：
  DUOZHI_LLM_API_KEY    必填（或设置 DUOZHI_LLM_FAKE=1 使用离线假模型）
  DUOZHI_LLM_BASE_URL   例：https://api.deepseek.com  /  https://api.anthropic.com/v1/
  DUOZHI_LLM_MODEL      例：deepseek-chat  /  qwen-plus  /  claude-sonnet-5-5
  DUOZHI_LLM_CONCURRENCY 并发数，默认 4
  DUOZHI_LLM_RPM        每分钟最多发起的请求数（按端点计，跨线程；免费档限流的厂商用），缺省不限；DUOZHI_<ROLE>_RPM 可单独指定
特性：强制 JSON 输出与解析修复、失败重试、磁盘缓存（相同输入不重复计费，结果可复现）
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Callable, List, Optional

from loguru import logger

CACHE_DIR = Path(os.getenv("DUOZHI_CACHE_DIR", Path(__file__).parent / ".cache"))


def _is_private_host(host: str) -> bool:
    host = (host or "").strip("[]").lower()
    if not host:
        return False
    if host == "localhost" or host.startswith("127.") or host.startswith("10.") or host.startswith("192.168."):
        return True
    if host.startswith("172."):
        parts = host.split(".")
        if len(parts) > 1 and parts[1].isdigit() and 16 <= int(parts[1]) <= 31:
            return True
    return False


def _lan_http_client(base_url: str):
    """局域网 / 虚拟网地址直连：显式关掉 trust_env，避免本机 VPN/梯子把请求拦走。

    公网端点仍走默认（受 HTTP(S)_PROXY 影响），只有 127.* / 10.* / 192.168.* / 172.16-31.* / localhost 才直连。
    """
    host = (base_url or "").split("://", 1)[-1].split("/", 1)[0].split(":", 1)[0].strip("[]").lower()
    if not _is_private_host(host):
        return None
    try:
        import httpx

        return httpx.Client(trust_env=False, timeout=float(os.getenv("DUOZHI_LLM_TIMEOUT", "180")))
    except Exception:  # noqa: BLE001
        return None


def _ensure_no_proxy(*urls: str) -> None:
    """把局域网 base_url 的主机名与 DUOZHI_NO_PROXY 里的地址并入 NO_PROXY。

    局域网/虚拟网（ZeroTier 等）的网关如果经本机代理转发会连不上，这里统一兜住；
    公网域名（如 api.openai.com）不并入 NO_PROXY，避免绕过 HTTP(S)_PROXY；只追加、不覆盖用户已有的 NO_PROXY。
    """
    parts = [p.strip() for p in (os.environ.get("NO_PROXY") or "").split(",") if p.strip()]
    hosts = []
    for url in urls:
        if not url:
            continue
        host = url.split("://", 1)[-1].split("/", 1)[0].split(":", 1)[0]
        if host and _is_private_host(host):
            hosts.append(host)
    hosts += [p.strip() for p in (os.getenv("DUOZHI_NO_PROXY") or "").split(",") if p.strip()]
    changed = False
    for host in hosts:
        if host not in parts:
            parts.append(host)
            changed = True
    if changed and parts:
        joined = ",".join(parts)
        os.environ["NO_PROXY"] = joined
        os.environ["no_proxy"] = joined


class OutputTruncated(RuntimeError):
    """输出连续被截断（思考过程占满 max_tokens）：再重试也多半一样，由调用方拆小批量重做"""


_RATE_LOCK = threading.Lock()
_NEXT_SLOT: dict = {}  # 端点 -> 下一个可发起请求的时刻；限流按账号（端点）计，同端点的各角色共用


def _rate_wait(endpoint: str, rpm: float) -> None:
    """按每分钟请求数均匀排开同一端点的请求发起时刻（缓存命中不经过这里）"""
    if rpm <= 0:
        return
    with _RATE_LOCK:
        now = time.monotonic()
        slot = max(now, _NEXT_SLOT.get(endpoint, 0.0))
        _NEXT_SLOT[endpoint] = slot + 60.0 / rpm
    if slot > now:
        time.sleep(slot - now)


# 调用钩子：每次调用完成后依次调用 hook(rec)，rec 含角色、任务、输入、输出、耗时、token；操作台用它实时展示进度
HOOKS: List[Callable[[dict], None]] = []


def parse_json(text: str) -> Any:
    """容错解析：去掉 ```json 包裹、截取首个 JSON 对象/数组"""
    t = text.strip()
    t = re.sub(r"^```(?:json)?\s*|\s*```$", "", t)
    try:
        return json.loads(t)
    except json.JSONDecodeError:
        pass
    first_c = t.lstrip()[:1]
    pairs = (("{", "}"),) if first_c == "{" else (("[", "]"),) if first_c == "[" else (("{", "}"), ("[", "]"))
    for open_c, close_c in pairs:
        s, e = t.find(open_c), t.rfind(close_c)
        if s != -1 and e > s:
            try:
                return json.loads(t[s : e + 1])
            except json.JSONDecodeError:
                continue
    # 兜底修复：字符串内未转义的英文引号（如 "买断"）、尾逗号、截断等
    if first_c in "{[":
        try:
            import json_repair

            fixed = json_repair.loads(t)
            if isinstance(fixed, (dict, list)) and fixed:
                return fixed
        except Exception:  # noqa: BLE001
            pass
    raise ValueError(f"无法解析为 JSON：{t[:200]}")


def _load_env_file(path: Path = Path(".env.local")) -> None:
    """读取本地 .env.local（KEY=VALUE 每行一条），不覆盖已设置的环境变量；该文件不应提交到仓库"""
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


_load_env_file()


class LLM:
    def __init__(
        self,
        api_key: Optional[str] = None,
        base_url: Optional[str] = None,
        model: Optional[str] = None,
        temperature: float = 0.0,
        extra_body: Optional[dict] = None,
        role: str = "default",
        max_tokens: Optional[int] = None,
        rpm: Optional[float] = None,
    ):
        from openai import OpenAI

        self.role = role
        self.model = model or os.environ["DUOZHI_LLM_MODEL"]
        self.base_url = base_url or os.getenv("DUOZHI_LLM_BASE_URL") or ""
        _ensure_no_proxy(self.base_url)
        http_client = _lan_http_client(self.base_url)
        self.client = OpenAI(
            api_key=api_key or os.environ["DUOZHI_LLM_API_KEY"],
            base_url=self.base_url or None,
            max_retries=0,
            timeout=float(os.getenv("DUOZHI_LLM_TIMEOUT", "180")),
            **({"http_client": http_client} if http_client is not None else {}),
        )
        # 每分钟请求上限：角色单独指定（DUOZHI_<ROLE>_RPM）优先，否则用 DUOZHI_LLM_RPM；0 不限
        self.rpm = rpm if rpm is not None else float(os.getenv("DUOZHI_LLM_RPM", "0") or 0)
        self.temperature = temperature
        # 部分新模型（Claude 5 系 / GPT-5 系）不接受 temperature：先按配置尝试，报错后自动省略
        self._omit_temperature = os.getenv("DUOZHI_OMIT_TEMPERATURE", "0") == "1"
        # 厂商专有参数，例：智谱 '{"thinking":{"type":"enabled","effort":"low"}}'
        self.extra_body = (
            extra_body if extra_body is not None else json.loads(os.getenv("DUOZHI_LLM_EXTRA", "{}") or "{}")
        )
        # 单次输出上限：各厂商上限不同（DeepSeek 等可到 32000，部分厂商只允许 8192）
        self.max_tokens = max_tokens or int(os.getenv("DUOZHI_LLM_MAX_TOKENS", "32000"))
        self.usage = {"calls": 0, "cached": 0, "prompt_tokens": 0, "completion_tokens": 0, "errors": 0}
        CACHE_DIR.mkdir(parents=True, exist_ok=True)

    def _dump(
        self, task: str, system: str, user: str, output, cached: bool, secs: float = 0.0, tokens: tuple = (0, 0)
    ) -> None:
        """DUOZHI_IO_DUMP=<文件>：把每次调用的完整输入输出追加写入 jsonl，便于审阅与演示；并通知 HOOKS"""
        rec = {
            "role": self.role,
            "task": task,
            "model": self.model,
            "cached": cached,
            "system": system,
            "user": user,
            "output": output,
        }
        for h in HOOKS:
            h({**rec, "secs": round(secs, 1), "prompt_tokens": tokens[0], "completion_tokens": tokens[1]})
        path = os.getenv("DUOZHI_IO_DUMP")
        if not path:
            return
        with open(path, "a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")

    def _cache_path(self, task: str, system: str, user: str) -> Path:
        # 厂商参数（如思考模式开关）会改变输出，必须计入缓存键
        extra = json.dumps(self.extra_body, sort_keys=True) if self.extra_body else ""
        # DUOZHI_CACHE_SALT_<TASK>：给某类调用换一个缓存键，用于重复采样、测量随机波动
        salt = os.getenv(f"DUOZHI_CACHE_SALT_{task.split('-')[0].upper()}", "")
        h = hashlib.sha256(f"{self.model}\n{extra}\n{salt}{task}\n{system}\n{user}".encode()).hexdigest()[:24]
        return CACHE_DIR / f"{task}-{h}.json"

    def json(
        self,
        task: str,
        system: str,
        user: str,
        retries: int = 6,
        max_tokens: Optional[int] = None,
    ) -> Any:
        max_tokens = max_tokens or self.max_tokens
        cp = self._cache_path(task, system, user)
        t0 = time.time()
        no_cache = os.getenv("DUOZHI_NO_CACHE", "0") == "1"
        if cp.exists() and not no_cache:
            self.usage["cached"] += 1
            data = json.loads(cp.read_text(encoding="utf-8"))
            self._dump(task, system, user, data, True)
            return data
        last_err = None
        truncated = 0
        for attempt in range(retries):
            try:
                # 流式接收：思考模型单次请求可能超过 5 分钟，非流式长连接会被网络中间层切断
                _rate_wait(self.base_url, self.rpm)
                is_oai_reasoning = self.model.startswith(("gpt-5", "o1", "o3", "o4"))
                token_kw = {"max_completion_tokens": max_tokens} if is_oai_reasoning else {"max_tokens": max_tokens}
                kwargs = dict(
                    model=self.model,
                    **token_kw,
                    extra_body=self.extra_body or None,
                    stream=True,
                    stream_options={"include_usage": True},
                    messages=[
                        {"role": "system", "content": system + "\n\n只输出 JSON，不要输出任何其他文字。"},
                        {"role": "user", "content": user},
                    ],
                )
                # 新一代模型（如 Claude 5 系、GPT-5 系）不再接受 temperature，报错后自动去掉并记住
                if not self._omit_temperature and not is_oai_reasoning:
                    kwargs["temperature"] = self.temperature
                stream = self.client.chat.completions.create(**kwargs)
                parts, finish, pt, ct = [], None, 0, 0
                for chunk in stream:
                    if getattr(chunk, "usage", None):
                        pt, ct = chunk.usage.prompt_tokens or 0, chunk.usage.completion_tokens or 0
                        self.usage["prompt_tokens"] += pt
                        self.usage["completion_tokens"] += ct
                    if chunk.choices:
                        d = chunk.choices[0].delta
                        if d and d.content:
                            parts.append(d.content)
                        finish = chunk.choices[0].finish_reason or finish
                self.usage["calls"] += 1
                content = "".join(parts)
                if finish == "length":
                    truncated += 1
                    if truncated >= 2:
                        raise OutputTruncated(f"[{task}] 输出连续 {truncated} 次被截断（思考过程占满 max_tokens）")
                    raise ValueError("输出被截断（思考过程占满 max_tokens），请调小批量或调大 DUOZHI_LLM_MAX_TOKENS")
                data = parse_json(content)
                cp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
                self._dump(task, system, user, data, False, time.time() - t0, (pt, ct))
                return data
            except OutputTruncated:
                raise
            except Exception as e:  # noqa: BLE001
                last_err = e
                msg = str(e)
                if "temperature" in msg and ("deprecated" in msg or "unsupported" in msg.lower() or "not support" in msg.lower()):
                    if not self._omit_temperature:
                        self._omit_temperature = True
                        logger.warning(f"[{task}] 该模型不接受 temperature，后续请求将自动省略")
                        continue  # 立刻重试一次，不计退避
                self.usage["errors"] += 1
                logger.warning(f"[{task}] 第 {attempt + 1} 次调用失败：{msg[:200]}")
                time.sleep(min(60, 3 * 2**attempt))  # 限流/过载时退避
        raise RuntimeError(f"[{task}] 调用失败：{last_err}")


def pmap(fn: Callable, items: List, workers: Optional[int] = None) -> List:
    workers = workers or int(os.getenv("DUOZHI_LLM_CONCURRENCY", "4"))
    with ThreadPoolExecutor(max_workers=workers) as ex:
        return list(ex.map(fn, items))


ROLES = (
    "PARSE",
    "SCREEN",
    "EXTRACT",
    "ADVOCATE",
    "CHECKER",
    "ARBITER",
    "SELECTOR",
    "RANKER",
    "REVIEWER",
    "CALIBRATOR",
    "JUDGE",
)


def get_llm(role: Optional[str] = None):
    """按角色取模型：优先 DUOZHI_<ROLE>_MODEL / _API_KEY / _BASE_URL / _EXTRA，缺省回落到 DUOZHI_LLM_*。
    例：初筛走 DeepSeek，其余走智谱
      DUOZHI_SCREEN_MODEL=deepseek-flash  DUOZHI_SCREEN_BASE_URL=https://api.deepseek.com  DUOZHI_SCREEN_API_KEY=sk-...
    """
    if os.getenv("DUOZHI_LLM_FAKE") == "1":
        from duozhi.fake_llm import FakeLLM

        return FakeLLM()
    from duozhi import model_config

    r = (role or "").upper()
    g = lambda k: os.getenv(f"DUOZHI_{r}_{k}") if r else None  # noqa: E731
    extra = g("EXTRA")
    # 角色单独指定了端点但没给 Key 时，按端点找对应厂商的 Key（.env.local 里的 DUOZHI_KEY_<厂商>）
    key = g("API_KEY") or (model_config.key_for(g("BASE_URL")) if g("BASE_URL") else None)
    return LLM(
        api_key=key,
        base_url=g("BASE_URL"),
        model=g("MODEL"),
        extra_body=json.loads(extra) if extra else None,
        role=r or "default",
        max_tokens=int(g("MAX_TOKENS")) if g("MAX_TOKENS") else None,
        rpm=float(g("RPM")) if g("RPM") else None,
    )
