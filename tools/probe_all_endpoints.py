import json
import urllib.error
import urllib.request

candidates = [
    ("Agnes (Current)", "https://apihub.agnes-ai.cn/v1", "agnes-2.5-flash", "sk-8ZikoxEQNyKstZRu2HjUxEcCA2VCKIWRn6JasNkpzzHcQPO1"),
    ("ZeroTier Gateway", "http://192.168.196.100:8099/v1", "gemini-3.5-flash", "cpf-gemini-lan-key"),
    ("DeepSeek (deepseek-chat)", "https://api.deepseek.com", "deepseek-chat", "sk-7da4097973b344cb98376b3f4a1a64bb"),
    ("DeepSeek (v1 / deepseek-chat)", "https://api.deepseek.com/v1", "deepseek-chat", "sk-7da4097973b344cb98376b3f4a1a64bb"),
    ("Google Gemini", "https://generativelanguage.googleapis.com/v1beta/openai/", "gemini-2.5-flash", "AQ.Ab8RN6LBs8CI9jZxu-m00LUGsZy6O8oNj_JtDkmBm3dqqpsVNg"),
]

for name, base, model, key in candidates:
    print(f"=== {name} ({model}) ===")
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    data = json.dumps({"model": model, "messages": [{"role": "user", "content": "请只回复四个字：测试成功"}], "max_tokens": 50}).encode("utf-8")
    req = urllib.request.Request(
        f"{base.rstrip('/')}/chat/completions",
        data=data,
        headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"}
    )
    try:
        res = opener.open(req, timeout=15).read().decode("utf-8")
        d = json.loads(res)
        content = (d.get("choices") or [{}])[0].get("message", {}).get("content", "")
        print(f"  [SUCCESS 200] {content!r}")
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", "ignore")[:300]
        print(f"  [HTTP ERROR {e.code}] {body}")
    except Exception as e:
        print(f"  [FAILED {type(e).__name__}] {e}")
