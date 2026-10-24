"""
按智能体配置模型（操作台用）：每个角色选 DeepSeek / 智谱 / Google、模型名、是否开思考。
配置写入本进程的环境变量 DUOZHI_<ROLE>_*，下次运行生效；API Key 只存在内存里，不写盘。
"""

from __future__ import annotations

import json
import os
import time

PROVIDERS = {
    "deepseek": {
        "name": "DeepSeek",
        "base_url": "https://api.deepseek.com",
        "models": ["deepseek-flash"],
        "think_on": {"thinking": {"type": "enabled"}},
        "think_off": {"thinking": {"type": "disabled"}},
    },
    "zhipu": {
        "name": "智谱",
        "base_url": "https://open.bigmodel.cn/api/paas/v4/",
        "models": ["glm-4.5-flash", "glm-4-flash", "glm-5.3-flash"],
        "think_on": {"thinking": {"type": "enabled", "effort": "low"}},
        "think_off": {"thinking": {"type": "disabled"}},
    },
    "google": {
        "name": "Google",
        "base_url": "https://generativelanguage.googleapis.com/v1beta/openai/",
        "models": ["gemini-3.5-flash", "gemini-3.8-flash", "gemini-flash-latest", "gemini-3.1-pro-preview"],
        "think_on": {"reasoning_effort": "medium"},
        "think_off": {"reasoning_effort": "low"},
    },
}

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
    ("JUDGE", "评测员", "对照参考答案打分（不参与研判）", False),
]

KEYS: dict[str, str] = {}  # provider -> key（仅内存）


def provider_of(base_url: str | None) -> str | None:
    b = (base_url or "").lower()
    for pid, p in PROVIDERS.items():
        if p["base_url"].split("//")[1].split("/")[0] in b:
            return pid
    return None


def _env(role: str, k: str) -> str:
    return os.getenv(f"DUOZHI_{role}_{k}") or os.getenv(f"DUOZHI_LLM_{k}") or ""


def init_keys() -> None:
    """启动时从已有环境变量（.env.local 等）识别各厂商的 Key"""
    for r in [x[0] for x in ROLES] + ["LLM"]:
        base = os.getenv(f"DUOZHI_{r}_BASE_URL") if r != "LLM" else os.getenv("DUOZHI_LLM_BASE_URL")
        key = os.getenv(f"DUOZHI_{r}_API_KEY") if r != "LLM" else os.getenv("DUOZHI_LLM_API_KEY")
        pid = provider_of(base)
        if pid and key and pid not in KEYS:
            KEYS[pid] = key
    for pid, var in (("google", "GEMINI_API_KEY"), ("zhipu", "ZHIPU_API_KEY"), ("deepseek", "DEEPSEEK_API_KEY")):
        if os.getenv(var) and pid not in KEYS:
            KEYS[pid] = os.environ[var]


def _thinking(extra: str) -> bool:
    try:
        e = json.loads(extra or "{}")
    except json.JSONDecodeError:
        return False
    t = e.get("thinking", {})
    return (isinstance(t, dict) and t.get("type") == "enabled") or e.get("reasoning_effort") in ("medium", "high")


def current() -> dict:
    roles = []
    for r, label, desc, rec in ROLES:
        pid = provider_of(_env(r, "BASE_URL")) or "deepseek"
        roles.append(
            {
                "role": r,
                "label": label,
                "desc": desc,
                "recommend_thinking": rec,
                "provider": pid,
                "model": _env(r, "MODEL") or PROVIDERS[pid]["models"][0],
                "thinking": _thinking(_env(r, "EXTRA")),
            }
        )
    return {
        "providers": {
            pid: {"name": p["name"], "models": p["models"], "key_set": pid in KEYS} for pid, p in PROVIDERS.items()
        },
        "roles": roles,
    }


def apply(body: dict) -> dict:
    for pid, k in (body.get("keys") or {}).items():
        if pid in PROVIDERS and k and k.strip():
            KEYS[pid] = k.strip()
    missing = set()
    for r in body.get("roles") or []:
        role, pid = r.get("role"), r.get("provider")
        if role not in [x[0] for x in ROLES] or pid not in PROVIDERS:
            continue
        p = PROVIDERS[pid]
        os.environ[f"DUOZHI_{role}_BASE_URL"] = p["base_url"]
        os.environ[f"DUOZHI_{role}_MODEL"] = (r.get("model") or p["models"][0]).strip()
        os.environ[f"DUOZHI_{role}_EXTRA"] = json.dumps(p["think_on"] if r.get("thinking") else p["think_off"])
        if pid in KEYS:
            os.environ[f"DUOZHI_{role}_API_KEY"] = KEYS[pid]
        else:
            os.environ.pop(f"DUOZHI_{role}_API_KEY", None)
            missing.add(p["name"])
    out = current()
    out["missing_keys"] = sorted(missing)
    return out


def problems() -> list:
    """缺 Key 的角色（运行前检查，避免把一家的 Key 发给另一家）"""
    out = []
    for r in current()["roles"]:
        if (
            r["provider"] not in KEYS
            and not os.getenv(f"DUOZHI_{r['role']}_API_KEY")
            and not (provider_of(os.getenv("DUOZHI_LLM_BASE_URL")) == r["provider"] and os.getenv("DUOZHI_LLM_API_KEY"))
        ):
            out.append(f"{r['label']}（{PROVIDERS[r['provider']]['name']}）")
    return out


def snapshot() -> list:
    """运行时记录所用配置（不含 Key）"""
    return [{k: r[k] for k in ("role", "label", "provider", "model", "thinking")} for r in current()["roles"]]


def test(pid: str, model: str, key: str | None = None) -> dict:
    """发一个极小的请求，检查 Key、网络和模型名是否可用（不走缓存）"""
    from openai import OpenAI

    p = PROVIDERS.get(pid)
    if not p:
        return {"ok": False, "error": "未知厂商"}
    k = (key or "").strip() or KEYS.get(pid)
    if not k:
        return {"ok": False, "error": "没有 API Key"}
    t0 = time.time()
    try:
        c = OpenAI(api_key=k, base_url=p["base_url"], max_retries=0, timeout=30)
        r = c.chat.completions.create(
            model=model or p["models"][0], max_tokens=16, messages=[{"role": "user", "content": "回复：好"}]
        )
        if key:
            KEYS[pid] = k
        return {"ok": True, "ms": int((time.time() - t0) * 1000), "reply": (r.choices[0].message.content or "")[:20]}
    except Exception as e:  # noqa: BLE001
        msg = str(e)
        for kk in (k,):
            msg = msg.replace(kk, "***")
        return {"ok": False, "error": msg[:200]}
