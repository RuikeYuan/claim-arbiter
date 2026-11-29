"""
按智能体配置模型（操作台用）：每个角色选厂商、模型名、是否开思考。
所有厂商都走 OpenAI 兼容接口；"自定义"可接任何兼容端点（vLLM、OneAPI、公司内网网关等）。
配置写入本进程的环境变量 DUOZHI_<ROLE>_*，下次运行生效；API Key 默认只存在内存里，
勾选"保存到本机"时写入 .env.local（已在 .gitignore / .dockerignore 中排除）。
"""

from __future__ import annotations

import json
import os
import re
import time
from pathlib import Path

ENV_FILE = Path(".env.local")

# think_on / think_off 为 None 表示该厂商没有统一的思考开关，界面上不可勾选
# max_tokens：单次输出上限，取各厂商常见模型都能接受的值
PROVIDERS = {
    # ---- 国内 ----
    "agnes": {
        "name": "Agnes AI",
        "region": "cn",
        "base_url": "https://apihub.agnes-ai.cn/v1",
        "models": ["agnes-2.5-flash", "agnes-3.0-flash", "agnes-2.5-pro-alpha"],
        "think_on": None,
        "think_off": None,
        "key_url": "https://platform.agnes-ai.cn/settings/apiKeys",
        "note": "agnes-2.5-flash 免费且自带推理；免费档每分钟约 10 次请求，.env.local 设 DUOZHI_LLM_RPM=9 自动限速。agnes-2.5-pro-alpha 需付费",
    },
    "deepseek": {
        "name": "DeepSeek",
        "region": "cn",
        "base_url": "https://api.deepseek.com",
        "models": ["deepseek-flash"],
        "think_on": {"thinking": {"type": "enabled"}},
        "think_off": {"thinking": {"type": "disabled"}},
        "key_url": "https://platform.deepseek.com/api_keys",
    },
    "zhipu": {
        "name": "智谱",
        "region": "cn",
        "base_url": "https://open.bigmodel.cn/api/paas/v4/",
        "models": ["glm-4.5-flash", "glm-4-flash", "glm-5.3-flash"],
        "think_on": {"thinking": {"type": "enabled", "effort": "low"}},
        "think_off": {"thinking": {"type": "disabled"}},
        "key_url": "https://open.bigmodel.cn/usercenter/apikeys",
    },
    "qwen": {
        "name": "通义千问",
        "region": "cn",
        "base_url": "https://dashscope.aliyuncs.com/compatible-mode/v1",
        "models": ["qwen-plus", "qwen-turbo", "qwen-max", "qwen3-235b-a22b"],
        "think_on": {"enable_thinking": True},
        "think_off": {"enable_thinking": False},
        "max_tokens": 8192,
        "key_url": "https://bailian.console.aliyun.com/",
    },
    "moonshot": {
        "name": "Kimi",
        "region": "cn",
        "base_url": "https://api.moonshot.cn/v1",
        "models": ["kimi-k2-turbo-preview", "moonshot-v1-32k"],
        "think_on": None,
        "think_off": None,
        "max_tokens": 8192,
        "key_url": "https://platform.moonshot.cn/console/api-keys",
    },
    "doubao": {
        "name": "豆包（火山方舟）",
        "region": "cn",
        "base_url": "https://ark.cn-beijing.volces.com/api/v3",
        "models": ["doubao-seed-1-6-flash", "doubao-seed-1-6"],
        "think_on": {"thinking": {"type": "enabled"}},
        "think_off": {"thinking": {"type": "disabled"}},
        "max_tokens": 16384,
        "note": "模型名也可填方舟控制台的推理接入点 ID（ep-…）",
        "key_url": "https://console.volcengine.com/ark",
    },
    "hunyuan": {
        "name": "腾讯混元",
        "region": "cn",
        "base_url": "https://api.hunyuan.cloud.tencent.com/v1",
        "models": ["hunyuan-turbos-latest", "hunyuan-lite"],
        "think_on": None,
        "think_off": None,
        "max_tokens": 8192,
        "key_url": "https://console.cloud.tencent.com/hunyuan/api-key",
    },
    "qianfan": {
        "name": "百度千帆",
        "region": "cn",
        "base_url": "https://qianfan.baidubce.com/v2",
        "models": ["ernie-4.5-turbo-128k", "ernie-speed-128k"],
        "think_on": None,
        "think_off": None,
        "max_tokens": 8192,
        "key_url": "https://console.bce.baidu.com/qianfan/",
    },
    "minimax": {
        "name": "MiniMax",
        "region": "cn",
        "base_url": "https://api.minimaxi.com/v1",
        "models": ["MiniMax-M1", "MiniMax-Text-01"],
        "think_on": None,
        "think_off": None,
        "max_tokens": 8192,
        "key_url": "https://platform.minimaxi.com/",
    },
    "siliconflow": {
        "name": "硅基流动",
        "region": "cn",
        "base_url": "https://api.siliconflow.cn/v1",
        "models": ["deepseek-ai/DeepSeek-V3", "Qwen/Qwen3-32B"],
        "think_on": {"enable_thinking": True},
        "think_off": {"enable_thinking": False},
        "max_tokens": 8192,
        "key_url": "https://cloud.siliconflow.cn/account/ak",
    },
    # ---- 国外 ----
    "openai": {
        "name": "OpenAI",
        "region": "intl",
        "base_url": "https://api.openai.com/v1",
        "models": ["gpt-4.1-mini", "gpt-4o-mini", "gpt-4.1"],
        "think_on": None,
        "think_off": None,
        "max_tokens": 16384,
        "key_url": "https://platform.openai.com/api-keys",
    },
    "anthropic": {
        "name": "Anthropic Claude",
        "region": "intl",
        "base_url": "https://api.anthropic.com/v1/",
        "models": ["claude-haiku-5-5", "claude-sonnet-5-5", "claude-opus-5-5"],
        "think_on": None,
        "think_off": None,
        "max_tokens": 16384,
        "key_url": "https://console.anthropic.com/settings/keys",
    },
    "google": {
        "name": "Google Gemini",
        "region": "intl",
        "base_url": "https://generativelanguage.googleapis.com/v1beta/openai/",
        "models": ["gemini-1.5-flash", "gemini-2.0-flash", "gemini-1.5-pro"],
        "think_on": {"reasoning_effort": "medium"},
        "think_off": {"reasoning_effort": "low"},
        "key_url": "https://aistudio.google.com/apikey",
    },
    "openrouter": {
        "name": "OpenRouter",
        "region": "intl",
        "base_url": "https://openrouter.ai/api/v1",
        "models": ["deepseek/deepseek-chat", "openai/gpt-4o-mini", "google/gemini-2.5-flash"],
        "think_on": None,
        "think_off": None,
        "max_tokens": 16384,
        "note": "一个 Key 调用多家模型，模型名带厂商前缀",
        "key_url": "https://openrouter.ai/keys",
    },
    # ---- 本地 / 自定义 ----
    "ollama": {
        "name": "Ollama（本地）",
        "region": "local",
        "base_url": "http://127.0.0.1:11434/v1",
        "models": ["qwen3:8b", "llama3.1:8b"],
        "think_on": None,
        "think_off": None,
        "max_tokens": 8192,
        "key_required": False,
        "note": "本机运行 ollama serve 后即可使用，不需要 Key；Docker 内运行时改用「自定义」填宿主机地址",
        "key_url": "https://ollama.com/download",
    },
    "custom": {
        "name": "自定义（OpenAI 兼容）",
        "region": "local",
        "base_url": "",
        "models": [],
        "think_on": None,
        "think_off": None,
        "key_required": False,
        "editable": True,
        "note": "任何 OpenAI 兼容端点：vLLM、OneAPI、公司内网网关等",
    },
}
DEFAULT_MAX_TOKENS = 32000
REGIONS = {"cn": "国内", "intl": "国外", "local": "本地 / 自定义"}

# 角色、中文名、职责、推荐是否思考（v18 配置）
ROLES = [
    ("PARSE", "问题解析", "把问题拆成对立的说法", False),
    ("SCREEN", "初筛", "逐段判断与问题是否相关（调用量最大）", False),
    ("EXTRACT", "事实抽取", "抽取结构化事实与来源等级", False),
    ("ADVOCATE", "辩护人", "为每个说法找最强论证", True),
    ("CHECKER", "核查员", "查口径、时效、来源、缺证、越界", True),
    ("ARBITER", "仲裁者", "按规则裁决并写结论", True),
    ("SELECTOR", "证据挑选员", "逐条判定支撑 / 冲突 / 无关", False),
    ("RANKER", "证据精选员", "从相关证据中挑关键冲突证据", True),
    ("REVIEWER", "审校员", "检查结论风险，影响置信度", True),
    ("CALIBRATOR", "结论校准员", "审校员指出越界断言时改写结论", True),
    ("JUDGE", "评测员", "对照参考答案打分（不参与研判）", False),
]

KEYS: dict[str, str] = {}  # provider -> key（仅内存）
LEGACY_KEY_VARS = {"google": "GEMINI_API_KEY", "zhipu": "ZHIPU_API_KEY", "deepseek": "DEEPSEEK_API_KEY"}


def _custom_init() -> None:
    c = PROVIDERS["custom"]
    c["base_url"] = os.getenv("DUOZHI_CUSTOM_BASE_URL", "").strip()
    c["models"] = [m.strip() for m in os.getenv("DUOZHI_CUSTOM_MODELS", "").split(",") if m.strip()]


_custom_init()


def _host(url: str) -> str:
    return url.split("//", 1)[-1].split("/", 1)[0].lower() if url else ""


def provider_of(base_url: str | None) -> str | None:
    h = _host(base_url or "")
    if not h:
        return None
    for pid, p in PROVIDERS.items():
        if p["base_url"] and _host(p["base_url"]) == h:
            return pid
    return None


def key_required(pid: str) -> bool:
    return PROVIDERS[pid].get("key_required", True)


def key_for(base_url: str | None) -> str | None:
    """按端点找对应厂商的 Key（角色未单独配置 Key 时用），避免把一家的 Key 发给另一家"""
    pid = provider_of(base_url)
    if not pid:
        return None
    k = KEYS.get(pid) or os.getenv(f"DUOZHI_KEY_{pid.upper()}") or os.getenv(LEGACY_KEY_VARS.get(pid, "-"))
    if k:
        return k
    return None if key_required(pid) else "none"


def _env(role: str, k: str) -> str:
    return os.getenv(f"DUOZHI_{role}_{k}") or os.getenv(f"DUOZHI_LLM_{k}") or ""


def init_keys() -> None:
    """启动时从已有环境变量（.env.local 等）识别各厂商的 Key"""
    _custom_init()
    for pid in PROVIDERS:
        k = os.getenv(f"DUOZHI_KEY_{pid.upper()}")
        if k:
            KEYS[pid] = k
    for r in [x[0] for x in ROLES] + ["LLM"]:
        pid = provider_of(os.getenv(f"DUOZHI_{r}_BASE_URL"))
        key = os.getenv(f"DUOZHI_{r}_API_KEY")
        if pid and key and pid not in KEYS:
            KEYS[pid] = key
    for pid, var in LEGACY_KEY_VARS.items():
        if os.getenv(var) and pid not in KEYS:
            KEYS[pid] = os.environ[var]


def _thinking(extra: str) -> bool:
    try:
        e = json.loads(extra or "{}")
    except json.JSONDecodeError:
        return False
    t = e.get("thinking", {})
    return (
        (isinstance(t, dict) and t.get("type") == "enabled")
        or e.get("reasoning_effort") in ("medium", "high")
        or e.get("enable_thinking") is True
    )


def _has_key(pid: str) -> bool:
    return pid in KEYS or not key_required(pid)


def current() -> dict:
    roles = []
    for r, label, desc, rec in ROLES:
        pid = provider_of(_env(r, "BASE_URL")) or "google"
        valid_models = PROVIDERS[pid]["models"] or [""]
        m = _env(r, "MODEL")
        if not m or (valid_models and m not in valid_models and pid != "custom"):
            m = valid_models[0]
        roles.append(
            {
                "role": r,
                "label": label,
                "desc": desc,
                "recommend_thinking": rec,
                "provider": pid,
                "model": m,
                "thinking": _thinking(_env(r, "EXTRA")),
            }
        )
    return {
        "providers": {
            pid: {
                "name": p["name"],
                "region": p["region"],
                "base_url": p["base_url"],
                "models": p["models"],
                "thinking": p["think_on"] is not None,
                "key_required": key_required(pid),
                "key_set": pid in KEYS,
                "editable": p.get("editable", False),
                "note": p.get("note", ""),
                "key_url": p.get("key_url", ""),
            }
            for pid, p in PROVIDERS.items()
        },
        "regions": REGIONS,
        "roles": roles,
        "saved": ENV_FILE.exists() and "DUOZHI_KEY_" in ENV_FILE.read_text(encoding="utf-8"),
    }


def _set_custom(body: dict) -> None:
    c = body.get("custom") or {}
    if "base_url" in c:
        PROVIDERS["custom"]["base_url"] = (c.get("base_url") or "").strip().rstrip("/")
        os.environ["DUOZHI_CUSTOM_BASE_URL"] = PROVIDERS["custom"]["base_url"]
    if "models" in c:
        ms = c["models"] if isinstance(c["models"], list) else str(c["models"]).split(",")
        PROVIDERS["custom"]["models"] = [m.strip() for m in ms if m and m.strip()]
        os.environ["DUOZHI_CUSTOM_MODELS"] = ",".join(PROVIDERS["custom"]["models"])


def apply(body: dict) -> dict:
    _set_custom(body)
    for pid, k in (body.get("keys") or {}).items():
        if pid in PROVIDERS and k and k.strip():
            KEYS[pid] = k.strip()
    missing = set()
    for r in body.get("roles") or []:
        role, pid = r.get("role"), r.get("provider")
        if role not in [x[0] for x in ROLES] or pid not in PROVIDERS:
            continue
        p = PROVIDERS[pid]
        if not p["base_url"]:
            missing.add(f"{p['name']}（未填接口地址）")
            continue
        os.environ[f"DUOZHI_{role}_BASE_URL"] = p["base_url"]
        os.environ[f"DUOZHI_{role}_MODEL"] = (r.get("model") or (p["models"] or [""])[0]).strip()
        # 没有思考开关的厂商写 {}：不发送厂商专有参数，也不回落到 DUOZHI_LLM_EXTRA
        think = p["think_on"] if r.get("thinking") else p["think_off"]
        os.environ[f"DUOZHI_{role}_EXTRA"] = json.dumps(think or {})
        os.environ[f"DUOZHI_{role}_MAX_TOKENS"] = str(p.get("max_tokens", DEFAULT_MAX_TOKENS))
        if pid in KEYS:
            os.environ[f"DUOZHI_{role}_API_KEY"] = KEYS[pid]
        elif not key_required(pid):
            os.environ[f"DUOZHI_{role}_API_KEY"] = "none"
        else:
            os.environ.pop(f"DUOZHI_{role}_API_KEY", None)
            missing.add(p["name"])
    if body.get("save"):
        save_env()
    out = current()
    out["missing_keys"] = sorted(missing)
    return out


_MANAGED = re.compile(
    r"^(DUOZHI_KEY_\w+|DUOZHI_CUSTOM_(BASE_URL|MODELS)|DUOZHI_("
    + "|".join(x[0] for x in ROLES)
    + r")_(BASE_URL|MODEL|EXTRA|MAX_TOKENS|API_KEY))\s*="
)


def save_env(path: Path = ENV_FILE) -> None:
    """把各厂商 Key 与各角色配置写入 .env.local；保留文件里其他行（并发、批量等）"""
    keep = []
    if path.exists():
        keep = [ln for ln in path.read_text(encoding="utf-8").splitlines() if not _MANAGED.match(ln.strip())]
    while keep and not keep[-1].strip():
        keep.pop()
    lines = ["", "# ---- 以下由操作台「模型配置」写入，可在网页上修改 ----"]
    lines += [f"DUOZHI_KEY_{pid.upper()}={k}" for pid, k in KEYS.items()]
    if PROVIDERS["custom"]["base_url"]:
        lines.append(f"DUOZHI_CUSTOM_BASE_URL={PROVIDERS['custom']['base_url']}")
        lines.append(f"DUOZHI_CUSTOM_MODELS={','.join(PROVIDERS['custom']['models'])}")
    for role, *_ in ROLES:
        for k in ("BASE_URL", "MODEL", "EXTRA", "MAX_TOKENS"):
            v = os.getenv(f"DUOZHI_{role}_{k}")
            if v:
                lines.append(f"DUOZHI_{role}_{k}={v}")
    path.write_text("\n".join(keep + lines) + "\n", encoding="utf-8")


def problems() -> list:
    """缺 Key 的角色（运行前检查，避免把一家的 Key 发给另一家）"""
    out = []
    for r in current()["roles"]:
        pid = r["provider"]
        if (
            not _has_key(pid)
            and not os.getenv(f"DUOZHI_{r['role']}_API_KEY")
            and not (provider_of(os.getenv("DUOZHI_LLM_BASE_URL")) == pid and os.getenv("DUOZHI_LLM_API_KEY"))
        ):
            out.append(f"{r['label']}（{PROVIDERS[pid]['name']}）")
    return out


def snapshot() -> list:
    """运行时记录所用配置（不含 Key）"""
    return [{k: r[k] for k in ("role", "label", "provider", "model", "thinking")} for r in current()["roles"]]


def test(pid: str, model: str, key: str | None = None, custom: dict | None = None) -> dict:
    """发一个极小的请求，检查 Key、网络和模型名是否可用（不走缓存）"""
    from openai import OpenAI

    p = PROVIDERS.get(pid)
    if not p:
        return {"ok": False, "error": "未知厂商"}
    if pid == "custom" and custom:
        _set_custom({"custom": custom})
    if not p["base_url"]:
        return {"ok": False, "error": "请先填写接口地址"}
    k = (key or "").strip() or KEYS.get(pid) or ("" if key_required(pid) else "none")
    if not k:
        return {"ok": False, "error": "没有 API Key"}
    valid_models = p.get("models") or [""]
    if not model or (valid_models and model not in valid_models and pid != "custom"):
        model = valid_models[0]
    if not model:
        return {"ok": False, "error": "请先填写模型名"}
    t0 = time.time()
    try:
        c = OpenAI(api_key=k, base_url=p["base_url"], max_retries=0, timeout=30)
        r = c.chat.completions.create(model=model, max_tokens=16, messages=[{"role": "user", "content": "回复：好"}])
        if key:
            KEYS[pid] = k
        return {"ok": True, "ms": int((time.time() - t0) * 1000), "reply": (r.choices[0].message.content or "")[:20]}
    except Exception as e:  # noqa: BLE001
        err_msg = str(e)
        if hasattr(e, "body") and isinstance(e.body, dict):
            inner = e.body.get("error", {})
            if isinstance(inner, dict) and inner.get("message"):
                err_msg = inner["message"]
            elif isinstance(inner, str):
                err_msg = inner
        elif hasattr(e, "message") and e.message:
            err_msg = str(e.message)
        return {"ok": False, "error": err_msg.replace(k, "***")[:300]}
