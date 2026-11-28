#!/usr/bin/env python3
"""生成流水线 Bailu 兼容请求头回归。"""
import io
import json
import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import gen_llm  # noqa: E402


class GenLlmHeadersTest(unittest.TestCase):
    def test_bailu_request_uses_browser_user_agent(self):
        body = (
            'data: {"choices":[{"delta":{"content":"正文"}}]}\n\n'
            'data: [DONE]\n\n'
        ).encode("utf-8")
        seen = {}

        def fake_urlopen(request, timeout=None):
            seen["user_agent"] = request.get_header("User-agent")
            seen["payload"] = json.loads(request.data.decode("utf-8"))
            return io.BytesIO(body)

        with mock.patch.object(gen_llm.urllib.request, "urlopen", side_effect=fake_urlopen):
            text = gen_llm.call_llm(
                "https://bailucode.com/openapi/v1/chat/completions",
                "bailu-2.8",
                "system",
                "user",
                "sk-short",
                100,
                retries=0,
            )
        self.assertEqual("正文", text)
        self.assertIn("Mozilla/5.0", seen["user_agent"])
        self.assertEqual(20000, seen["payload"]["max_tokens"])


if __name__ == "__main__":
    unittest.main()
