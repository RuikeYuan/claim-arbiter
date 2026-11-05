"""模型配置：多厂商切换、Key 按端点归属、保存到 .env.local。不发网络请求。

运行：python -m unittest discover tests
"""

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from duozhi import model_config as mc


class ModelConfigTest(unittest.TestCase):
    def setUp(self):
        self.env = mock.patch.dict(os.environ, {}, clear=False)
        self.env.start()
        self.keys = dict(mc.KEYS)
        mc.KEYS.clear()

    def tearDown(self):
        self.env.stop()
        mc.KEYS.clear()
        mc.KEYS.update(self.keys)

    def test_every_provider_resolves_from_its_endpoint(self):
        for pid, p in mc.PROVIDERS.items():
            if p["base_url"]:
                self.assertEqual(mc.provider_of(p["base_url"]), pid)

    def test_apply_provider_with_thinking_switch(self):
        out = mc.apply({"keys": {"qwen": "sk-q"}, "roles": [{"role": "ARBITER", "provider": "qwen", "thinking": True}]})
        self.assertEqual(os.environ["DUOZHI_ARBITER_BASE_URL"], mc.PROVIDERS["qwen"]["base_url"])
        self.assertEqual(json.loads(os.environ["DUOZHI_ARBITER_EXTRA"]), {"enable_thinking": True})
        self.assertEqual(os.environ["DUOZHI_ARBITER_API_KEY"], "sk-q")
        self.assertEqual(out["missing_keys"], [])

    def test_provider_without_thinking_sends_no_vendor_params(self):
        # 写 {} 而不是留空：留空会回落到 DUOZHI_LLM_EXTRA，把 DeepSeek 的参数发给别家
        mc.apply({"keys": {"anthropic": "sk-a"}, "roles": [{"role": "SCREEN", "provider": "anthropic", "thinking": True}]})
        self.assertEqual(os.environ["DUOZHI_SCREEN_EXTRA"], "{}")
        self.assertEqual(os.environ["DUOZHI_SCREEN_MAX_TOKENS"], "16384")
        mc.apply({"keys": {"openai": "sk-o"}, "roles": [{"role": "SCREEN", "provider": "openai", "thinking": False}]})
        self.assertEqual(os.environ["DUOZHI_SCREEN_EXTRA"], "{}")
        mc.apply({"keys": {"openai": "sk-o"}, "roles": [{"role": "SCREEN", "provider": "openai", "thinking": True}]})
        self.assertEqual(json.loads(os.environ["DUOZHI_SCREEN_EXTRA"]), {"reasoning_effort": "medium"})

    def test_missing_key_reported_and_not_borrowed(self):
        mc.KEYS["deepseek"] = "sk-d"
        out = mc.apply({"roles": [{"role": "CHECKER", "provider": "moonshot"}]})
        self.assertIn("Kimi", out["missing_keys"])
        self.assertNotIn("DUOZHI_CHECKER_API_KEY", os.environ)
        self.assertIsNone(mc.key_for(mc.PROVIDERS["moonshot"]["base_url"]))

    def test_local_provider_needs_no_key(self):
        out = mc.apply({"roles": [{"role": "PARSE", "provider": "ollama"}]})
        self.assertEqual(out["missing_keys"], [])
        self.assertEqual(os.environ["DUOZHI_PARSE_API_KEY"], "none")

    def test_custom_endpoint(self):
        body = {"custom": {"base_url": "http://10.0.0.5:8000/v1/", "models": "m1, m2"}}
        mc.apply({**body, "roles": [{"role": "REVIEWER", "provider": "custom"}]})
        self.assertEqual(os.environ["DUOZHI_REVIEWER_BASE_URL"], "http://10.0.0.5:8000/v1")
        self.assertEqual(os.environ["DUOZHI_REVIEWER_MODEL"], "m1")
        self.assertEqual(mc.provider_of("http://10.0.0.5:8000/v1"), "custom")

    def test_save_env_keeps_other_lines_and_restores_keys(self):
        with tempfile.TemporaryDirectory() as tmp:
            f = Path(tmp) / ".env.local"
            f.write_text("DUOZHI_LLM_CONCURRENCY=12\nDUOZHI_ARBITER_API_KEY=old\n", encoding="utf-8")
            mc.apply({"keys": {"anthropic": "sk-a"}, "roles": [{"role": "ARBITER", "provider": "anthropic"}]})
            mc.save_env(f)
            text = f.read_text(encoding="utf-8")
            self.assertIn("DUOZHI_LLM_CONCURRENCY=12", text)
            self.assertIn("DUOZHI_KEY_ANTHROPIC=sk-a", text)
            self.assertNotIn("=old", text)
            # 重启后：角色只有端点没有 Key，按端点找回对应厂商的 Key
            mc.KEYS.clear()
            os.environ.pop("DUOZHI_ARBITER_API_KEY")
            os.environ["DUOZHI_KEY_ANTHROPIC"] = "sk-a"
            self.assertEqual(mc.key_for(os.environ["DUOZHI_ARBITER_BASE_URL"]), "sk-a")


if __name__ == "__main__":
    unittest.main()
