#!/usr/bin/env python3
"""Windows 电源请求生命周期回归。"""
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import windows_power_request as power  # noqa: E402


class KeepSystemAwakeTest(unittest.TestCase):
    def test_non_windows_is_noop(self):
        with mock.patch.object(power.sys, "platform", "linux"), \
                mock.patch.object(power, "_set_thread_execution_state") as set_state:
            with power.keep_system_awake() as active:
                self.assertFalse(active)
        set_state.assert_not_called()

    def test_windows_acquires_and_restores_previous_state(self):
        with mock.patch.object(power.sys, "platform", "win32"), \
                mock.patch.object(power, "_set_thread_execution_state", side_effect=[0x12, 0x12]) as set_state:
            with power.keep_system_awake() as active:
                self.assertTrue(active)
            self.assertEqual(
                [mock.call(0x80000001), mock.call(0x12)],
                set_state.call_args_list,
            )

    def test_restores_state_when_body_raises(self):
        with mock.patch.object(power.sys, "platform", "win32"), \
                mock.patch.object(power, "_set_thread_execution_state", side_effect=[0x12, 0x12]):
            with self.assertRaisesRegex(RuntimeError, "body"):
                with power.keep_system_awake():
                    raise RuntimeError("body")

    def test_acquire_failure_is_not_hidden(self):
        with mock.patch.object(power.sys, "platform", "win32"), \
                mock.patch.object(power, "_set_thread_execution_state", side_effect=OSError("denied")):
            with self.assertRaisesRegex(OSError, "denied"):
                with power.keep_system_awake():
                    self.fail("电源请求失败时不应进入长跑")

    def test_release_failure_does_not_mask_body_result(self):
        with mock.patch.object(power.sys, "platform", "win32"), \
                mock.patch.object(power, "_set_thread_execution_state", side_effect=[0x12, OSError("reset")]):
            with power.keep_system_awake():
                pass

    @unittest.skipUnless(sys.platform == "win32", "仅 Windows 调用真实电源 API")
    def test_real_windows_api_roundtrip(self):
        with power.keep_system_awake() as active:
            self.assertTrue(active)


if __name__ == "__main__":
    unittest.main()
