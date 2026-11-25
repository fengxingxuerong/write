#!/usr/bin/env python3
"""Provider 请求头、reasoning 预算与 bailu 显式兜底回归。"""
import json
import os
import sys
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import pipeline_llm as llm  # noqa: E402


class ProviderConfigTest(unittest.TestCase):
    def setUp(self):
        self.chains = (
            llm.PLANNER_CHAIN,
            llm.WRITER_CHAIN,
            llm.EDITOR_CHAIN,
            llm.VERIFIER_CHAIN,
            llm.WORLD_GUARDIAN_CHAIN,
            llm.CHIEF_EDITOR_CHAIN,
            llm.OUTLINE_REVIEWER_CHAIN,
            llm.BAILU_CHAIN,
        )
        self.saved_keys = [(provider, provider.get("key")) for chain in self.chains for provider in chain]
        self.addCleanup(self.restore)

    def restore(self):
        llm._configure_bailu_fallback(False)
        for provider, key in self.saved_keys:
            provider["key"] = key

    def test_bailu_chain_has_ua_and_reasoning_budget_guard(self):
        self.assertEqual(2, len(llm.BAILU_CHAIN))
        for provider in llm.BAILU_CHAIN:
            self.assertEqual(llm.BAILU, provider["url"])
            self.assertEqual("bailu-2.8", provider["model"])
            self.assertIn("User-Agent", provider["headers"])
            self.assertGreaterEqual(provider["min_tokens"], 8000)
            self.assertGreaterEqual(provider["max_tokens"], provider["min_tokens"])

    def test_default_setup_does_not_change_chain_membership(self):
        with mock.patch.object(llm, "_key", return_value=""), \
                mock.patch.dict(os.environ, {}, clear=True):
            self.assertTrue(llm.setup_keys())
        for chain in self.chains[:-1]:
            self.assertFalse(any(provider.get("url") == llm.BAILU for provider in chain))

    def test_explicit_fallback_appends_both_keys_once(self):
        env = {"NOVEL_KEY_BAILU_K1": "K1", "NOVEL_KEY_BAILU_K2": "K2"}
        with mock.patch.object(llm, "_key", return_value=""), \
                mock.patch.dict(os.environ, env, clear=True):
            self.assertTrue(llm.setup_keys(enable_bailu=True))
            self.assertTrue(llm.setup_keys(enable_bailu=True))
        for chain in self.chains[:-1]:
            bailu = [provider for provider in chain if provider.get("url") == llm.BAILU]
            self.assertEqual(2, len(bailu))
            self.assertIs(bailu[0], llm.BAILU_CHAIN[0])
            self.assertIs(bailu[1], llm.BAILU_CHAIN[1])
        self.assertEqual(["K1", "K2"], [provider["key"] for provider in llm.BAILU_CHAIN])

    def test_explicit_fallback_without_key_fails_without_appending(self):
        with mock.patch.object(llm, "_key", return_value=""), \
                mock.patch.dict(os.environ, {}, clear=True):
            self.assertFalse(llm.setup_keys(enable_bailu=True))
        for chain in self.chains[:-1]:
            self.assertFalse(any(provider.get("url") == llm.BAILU for provider in chain))

    def test_default_setup_removes_previous_explicit_fallback(self):
        env = {"NOVEL_KEY_BAILU_K1": "K1", "NOVEL_KEY_BAILU_K2": "K2"}
        with mock.patch.object(llm, "_key", return_value=""), \
                mock.patch.dict(os.environ, env, clear=True):
            llm.setup_keys(enable_bailu=True)
            llm.setup_keys()
        for chain in self.chains[:-1]:
            self.assertFalse(any(provider.get("url") == llm.BAILU for provider in chain))


class EffectiveBudgetTest(unittest.TestCase):
    def test_caller_budget_still_wins_without_provider_minimum(self):
        provider = {"max_tokens": 8000}
        self.assertEqual(4000, llm.effective_max_tokens(provider, 4000))

    def test_provider_minimum_clamps_small_reasoning_model_budget(self):
        provider = {"max_tokens": 12000, "min_tokens": 8000}
        self.assertEqual(8000, llm.effective_max_tokens(provider, 1500))
        self.assertEqual(12000, llm.effective_max_tokens(provider, 12000))

    def test_llm_call_sends_provider_headers_and_effective_budget(self):
        sent = {}

        def fake_urlopen(request, timeout=None):
            sent["payload"] = json.loads(request.data.decode("utf-8"))
            sent["headers"] = {name.lower(): value for name, value in request.header_items()}
            raise urllib.error.URLError("stop-after-capture")

        provider = dict(llm.BAILU_CHAIN[0])
        provider["key"] = "secret"
        with mock.patch.object(llm.urllib.request, "urlopen", fake_urlopen), \
                mock.patch.object(llm, "_in_cooldown", return_value=False), \
                mock.patch("builtins.print"):
            llm.llm_call(provider, "sys", "user", max_tokens=1500, retries=0)
        self.assertEqual(8000, sent["payload"]["max_tokens"])
        self.assertEqual(llm.BAILU_HEADERS["User-Agent"], sent["headers"]["user-agent"])
        self.assertEqual("Bearer secret", sent["headers"]["authorization"])


if __name__ == "__main__":
    unittest.main()
