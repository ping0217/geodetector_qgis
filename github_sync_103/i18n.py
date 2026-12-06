# -*- coding: utf-8 -*-
"""极简双语支持：按 QGIS 界面语言返回中文或英文，不依赖 .qm 翻译文件。

QGIS 把界面语言保存在 QgsSettings 的 ``locale/userLocale``（形如 ``zh_CN``、
``en_US``）。本模块只做一件事：每处界面文字给出中文、英文两份，按该设置二选一。

环境变量 ``GEODETECTOR_LANG`` 可强制指定语言（``zh`` 或 ``en``），仅用于测试。
"""

from __future__ import annotations

import os
import re

from qgis.core import QgsSettings

_english = None


def is_english() -> bool:
    """当前是否应使用英文（QGIS 界面语言非中文时为真）。"""
    global _english
    if _english is None:
        forced = os.environ.get("GEODETECTOR_LANG", "").strip().lower()
        if forced:
            _english = not forced.startswith("zh")
        else:
            try:
                locale = str(QgsSettings().value("locale/userLocale", "") or "")
            except Exception:
                locale = ""
            _english = not locale.lower().startswith("zh")
    return _english


def L(zh: str, en: str = "") -> str:
    """英文环境返回 en，其余返回 zh；未提供英文时一律返回中文。"""
    return en if (en and is_english()) else zh


# core.py 生成的分层描述形如「分位数·5层」「自然断点·6层（自动k=4）」
# 「类别变量（21 类）」「常数/类别」。这里把其中的中文部分换成英文。
_METHOD_BASE = {
    "分位数": "Quantile",
    "等间距": "Equal interval",
    "自然断点": "Natural breaks",
    "几何间隔": "Geometric interval",
    "标准差": "Std deviation",
}

_RE_NUMERIC = re.compile(
    r"^(分位数|等间距|自然断点|几何间隔|标准差)·(\d+)层(?:（自动k=(\d+)）)?$")
_RE_CATEGORY = re.compile(r"^类别变量（(\d+) 类）$")


def method_desc(desc) -> str:
    """把 core 返回的中文分层描述翻成英文；中文环境原样返回。"""
    text = str(desc)
    if not is_english():
        return text
    hit = _RE_NUMERIC.match(text)
    if hit:
        out = "%s · %s classes" % (_METHOD_BASE[hit.group(1)], hit.group(2))
        if hit.group(3):
            out += " (auto k=%s)" % hit.group(3)
        return out
    hit = _RE_CATEGORY.match(text)
    if hit:
        return "Categorical (%s classes)" % hit.group(1)
    if text == "常数/类别":
        return "Constant / categorical"
    return text
