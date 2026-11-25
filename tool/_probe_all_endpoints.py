#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""全端点体检探针（一次性工具，报告型、不做门禁）。

对「角色链 + 桌面预设」实际会调用的每一对 (端点, 模型, Key) 发一次 tiny
请求：先 GET /models 验鉴权，再 POST /chat/completions 验生成，记录延迟、
正文是否为空、HTTP 状态。成本可控：单发、max_tokens 按模型思考链留量，
提示词只要求两字回复。

用法：python tool/_probe_all_endpoints.py
产物：stdout 表格（同时落 verify-logs/probe_all_endpoints.txt）。
密钥只从 .env.local / 环境变量读取，输出不含密钥明文。
"""
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ENV_PATH = os.path.join(ROOT, ".env.local")

SENSE_BASE = "https://token.sensenova.cn/v1"
AMD_BASE = "https://developer.amd.com.cn/radeon/api/v1"
NV_BASE = "https://integrate.api.nvidia.com/v1"
OR_BASE = "https://openrouter.ai/api/v1"


def load_keys():
    keys = {}
    path = os.environ.get("NOVEL_KEY_FILE", ENV_PATH)
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            for line in f:
                m = re.match(r"^\s*(NOVEL_KEY_[A-Z0-9_]+)\s*=\s*(\S+)", line)
                if m:
                    keys[m.group(1)] = m.group(2)
    for name in (
        "NOVEL_KEY_AMD", "NOVEL_KEY_SENSE_K1", "NOVEL_KEY_SENSE_K2",
        "NOVEL_KEY_SENSE_K3", "NOVEL_KEY_NVIDIA", "NOVEL_KEY_OPENROUTER",
    ):
        v = os.environ.get(name, "").strip()
        if v:
            keys[name] = v
    return keys


def http_json(url, payload=None, headers=None, timeout=60):
    """返回 (status, body_dict_or_text)；网络层异常返回 (0, 消息)。"""
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    req = urllib.request.Request(
        url, data=data, headers=headers or {}, method="POST" if data else "GET")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", "replace")
            try:
                return resp.status, json.loads(raw)
            except ValueError:
                return resp.status, raw[:200]
    except urllib.error.HTTPError as e:
        try:
            body = e.read().decode("utf-8", "replace")[:200]
        except Exception:
            body = ""
        return e.code, body
    except Exception as e:  # 超时 / DNS / 连接重置
        return 0, f"{type(e).__name__}: {e}"


def probe_models(base, key):
    status, body = http_json(
        f"{base}/models", headers={"Authorization": f"Bearer {key}"}, timeout=30)
    if status == 200 and isinstance(body, dict):
        n = len(body.get("data", []))
        return "OK", f"{n} 个模型在架"
    return "FAIL", f"HTTP {status} {body if isinstance(body, str) else ''}"[:160]


def probe_chat(base, model, key, temp, extra=None, max_tokens=2000, timeout=90):
    payload = {
        "model": model,
        "messages": [{"role": "user", "content": "只回复两个字：好的"}],
        "temperature": temp,
        "max_tokens": max_tokens,
        "stream": False,
    }
    if extra:
        payload.update(extra)
    headers = {"Authorization": f"Bearer {key}", "Content-Type": "application/json"}
    sw = time.time()
    status, body = http_json(f"{base}/chat/completions", payload, headers, timeout)
    ms = int((time.time() - sw) * 1000)
    if status == 200 and isinstance(body, dict):
        try:
            content = body["choices"][0]["message"]["content"] or ""
        except (KeyError, IndexError, TypeError):
            return "FAIL", ms, "200 但响应结构异常"
        usage = body.get("usage", {})
        if not content.strip():
            return "EMPTY", ms, f"正文为空（思考链可能吃满 token；usage={usage}）"
        return "OK", ms, f"{len(content)} 字｜{content.strip()[:24]!r}"
    return "FAIL", ms, f"HTTP {status} {body if isinstance(body, str) else ''}"[:160]


def main():
    keys = load_keys()
    sense_thinking_off = {"enable_thinking": False}  # 商汤三件套之一

    # (标签, base, model, key名, temp, extra, max_tokens, timeout)
    chat_matrix = [
        # —— 商汤 K1 ——
        ("规划/审校 glm-5.2 K1", SENSE_BASE, "glm-5.2", "NOVEL_KEY_SENSE_K1", 1.0, sense_thinking_off, 2000, 90),
        ("写手/标题 dsf-flash K1", SENSE_BASE, "deepseek-v4-flash", "NOVEL_KEY_SENSE_K1", 0.8, sense_thinking_off, 1500, 60),
        # —— 商汤 K2 ——
        ("规划 glm-5.2 K2", SENSE_BASE, "glm-5.2", "NOVEL_KEY_SENSE_K2", 1.0, sense_thinking_off, 2000, 90),
        ("伏笔/守护 dsf-flash K2", SENSE_BASE, "deepseek-v4-flash", "NOVEL_KEY_SENSE_K2", 0.8, sense_thinking_off, 1500, 60),
        ("编辑 kimi-k3 K2", SENSE_BASE, "kimi-k3", "NOVEL_KEY_SENSE_K2", 1.0, None, 1500, 60),
        # —— 商汤 K3 ——
        ("编辑备 glm-5.2 K3", SENSE_BASE, "glm-5.2", "NOVEL_KEY_SENSE_K3", 1.0, sense_thinking_off, 2000, 90),
        ("状态/读者 dsf-flash K3", SENSE_BASE, "deepseek-v4-flash", "NOVEL_KEY_SENSE_K3", 0.8, sense_thinking_off, 1500, 60),
        # —— AMD ——
        ("AMD DeepSeek-V4-Flash", AMD_BASE, "DeepSeek-V4-Flash", "NOVEL_KEY_AMD", 0.8, None, 2000, 120),
        # —— NVIDIA ——
        ("NV deepseek-v4.1-flash", NV_BASE, "deepseek-ai/deepseek-v4.1-flash", "NOVEL_KEY_NVIDIA", 0.8, None, 1500, 120),
        ("NV glm-5.3（候选）", NV_BASE, "z-ai/glm-5.3", "NOVEL_KEY_NVIDIA", 1.0, None, 1500, 120),
        # —— OpenRouter（账户 0 余额预期 402，验证账户状态）——
        ("OR glm-5.3-flash（候选）", OR_BASE, "z-ai/glm-5.3-flash", "NOVEL_KEY_OPENROUTER", 0.8, None, 1000, 45),
    ]

    lines = []

    def emit(s=""):
        print(s, flush=True)
        lines.append(s)

    emit("=" * 88)
    emit("墨匠 · 全端点体检（单发 tiny 请求；密钥不回显）")
    emit("=" * 88)

    # ---- 阶段 1：鉴权（GET /models） ----
    emit("")
    emit("【阶段 1】鉴权体检 GET /models")
    model_probes = [
        ("商汤 K1", SENSE_BASE, "NOVEL_KEY_SENSE_K1"),
        ("商汤 K2", SENSE_BASE, "NOVEL_KEY_SENSE_K2"),
        ("商汤 K3", SENSE_BASE, "NOVEL_KEY_SENSE_K3"),
        ("AMD", AMD_BASE, "NOVEL_KEY_AMD"),
        ("NVIDIA", NV_BASE, "NOVEL_KEY_NVIDIA"),
        ("OpenRouter", OR_BASE, "NOVEL_KEY_OPENROUTER"),
    ]
    for name, base, key_name in model_probes:
        key = keys.get(key_name, "")
        if not key:
            emit(f"  {name:<12} SKIP（缺 {key_name}）")
            continue
        verdict, detail = probe_models(base, key)
        emit(f"  {name:<12} {verdict:<5} {detail}")
        time.sleep(0.5)

    # ---- 阶段 2：生成（chat/completions） ----
    emit("")
    emit("【阶段 2】生成体检 POST /chat/completions（每对单发）")
    stats = {"OK": 0, "EMPTY": 0, "FAIL": 0, "SKIP": 0}
    for label, base, model, key_name, temp, extra, mt, timeout in chat_matrix:
        key = keys.get(key_name, "")
        if not key:
            emit(f"  {label:<26} SKIP（缺 {key_name}）")
            stats["SKIP"] += 1
            continue
        verdict, ms, detail = probe_chat(base, model, key, temp, extra, mt, timeout)
        stats[verdict] += 1
        emit(f"  {label:<26} {verdict:<5} {ms:>6}ms  {detail}")
        time.sleep(1.0)  # 节制一点，避免自己把自己打成 429

    emit("")
    emit("=" * 88)
    emit(f"汇总：OK {stats['OK']} ｜ EMPTY {stats['EMPTY']} ｜ FAIL {stats['FAIL']} ｜ SKIP {stats['SKIP']}")
    emit("（EMPTY = HTTP 200 但正文为空——思考链吃满/模型行为异常，调用方按失败降级处理）")
    emit("=" * 88)

    out_dir = os.path.join(ROOT, "verify-logs")
    os.makedirs(out_dir, exist_ok=True)
    with open(os.path.join(out_dir, "probe_all_endpoints.txt"), "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")


if __name__ == "__main__":
    sys.exit(main())
