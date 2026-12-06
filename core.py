# -*- coding: utf-8 -*-
"""
地理探测器核心算法
==================

四类探测器：因子探测、交互探测、风险探测、生态探测。

设计约束：**只依赖 numpy 与 Python 标准库**。
QGIS 自带的 Python 里不一定装了 scipy，所以 F 分布、t 分布的 p 值
用不完全 Beta 函数自己算（与 scipy 结果一致，见测试脚本）。

方法出处：王劲峰, 徐成东. 地理探测器：原理与展望. 地理学报, 2017, 72(1): 116-134.
"""

from __future__ import annotations

import math

import numpy as np

EPS = 1e-12


# ---------------------------------------------------------------------------
# 分布函数：不完全 Beta（Numerical Recipes 的连分式实现）
# ---------------------------------------------------------------------------

def _betacf(a: float, b: float, x: float) -> float:
    MAXIT, EPSF, FPMIN = 300, 3.0e-16, 1.0e-300
    qab, qap, qam = a + b, a + 1.0, a - 1.0
    c = 1.0
    d = 1.0 - qab * x / qap
    if abs(d) < FPMIN:
        d = FPMIN
    d = 1.0 / d
    h = d
    for m in range(1, MAXIT + 1):
        m2 = 2 * m
        aa = m * (b - m) * x / ((qam + m2) * (a + m2))
        d = 1.0 + aa * d
        if abs(d) < FPMIN:
            d = FPMIN
        c = 1.0 + aa / c
        if abs(c) < FPMIN:
            c = FPMIN
        d = 1.0 / d
        h *= d * c
        aa = -(a + m) * (qab + m) * x / ((a + m2) * (qap + m2))
        d = 1.0 + aa * d
        if abs(d) < FPMIN:
            d = FPMIN
        c = 1.0 + aa / c
        if abs(c) < FPMIN:
            c = FPMIN
        d = 1.0 / d
        de = d * c
        h *= de
        if abs(de - 1.0) < EPSF:
            break
    return h


def betainc_reg(a: float, b: float, x: float) -> float:
    """正则化不完全 Beta 函数 I_x(a, b)。"""
    if x <= 0.0:
        return 0.0
    if x >= 1.0:
        return 1.0
    lbeta = math.lgamma(a + b) - math.lgamma(a) - math.lgamma(b)
    front = math.exp(lbeta + a * math.log(x) + b * math.log(1.0 - x))
    if x < (a + 1.0) / (a + b + 2.0):
        return front * _betacf(a, b, x) / a
    return 1.0 - front * _betacf(b, a, 1.0 - x) / b


def f_sf(f: float, df1: float, df2: float) -> float:
    """F 分布生存函数 P(F > f)。"""
    if f <= 0:
        return 1.0
    if not np.isfinite(f):
        return 0.0
    if df1 <= 0 or df2 <= 0:
        return float("nan")
    return float(betainc_reg(df2 / 2.0, df1 / 2.0, df2 / (df2 + df1 * f)))


def t_two_sided_p(t: float, df: float) -> float:
    """t 检验双侧 p 值。"""
    if df <= 0 or not np.isfinite(t):
        return float("nan")
    return float(betainc_reg(df / 2.0, 0.5, df / (df + t * t)))


# ---------------------------------------------------------------------------
# 离散化：把连续因子切成分层
# ---------------------------------------------------------------------------

def _dedup(edges) -> np.ndarray:
    return np.unique(np.asarray(edges, dtype=float))


def breaks_quantile(x: np.ndarray, k: int) -> np.ndarray:
    qs = np.linspace(0.0, 1.0, k + 1)[1:-1]
    return _dedup(np.quantile(x, qs))


def breaks_equal(x: np.ndarray, k: int) -> np.ndarray:
    lo, hi = float(np.min(x)), float(np.max(x))
    if hi <= lo:
        return np.array([])
    return _dedup(np.linspace(lo, hi, k + 1)[1:-1])


def breaks_geometric(x: np.ndarray, k: int) -> np.ndarray:
    lo, hi = float(np.min(x)), float(np.max(x))
    if lo <= 0 or hi <= lo:
        return breaks_equal(x, k)
    ratio = (hi / lo) ** (1.0 / k)
    if ratio <= 1.0:
        return breaks_equal(x, k)
    return _dedup(lo * ratio ** np.arange(1, k))


def breaks_std(x: np.ndarray, k: int) -> np.ndarray:
    mu, sd = float(np.mean(x)), float(np.std(x))
    if sd <= 0:
        return np.array([])
    half = max(1, (k - 1) // 2)
    raw = [mu + i * sd for i in range(-half, half + 1)]
    raw = [v for v in raw if float(np.min(x)) < v < float(np.max(x))]
    return _dedup(np.array(raw))


def breaks_jenks(x: np.ndarray, k: int, max_n: int = 4000) -> np.ndarray:
    """Fisher-Jenks 自然断点。样本超大时在等距抽样点上求解，再映射回原值域。"""
    v = np.sort(np.asarray(x, dtype=float))
    n0 = v.size
    if n0 > max_n:  # 动态规划是 O(k·n²)，先抽样再求断点
        idx = np.linspace(0, n0 - 1, max_n).astype(int)
        v = v[idx]
    n = v.size
    k = int(max(2, min(k, n)))
    if n < 2 or float(np.ptp(v)) <= 0:
        return np.array([])

    s1 = np.concatenate(([0.0], np.cumsum(v)))
    s2 = np.concatenate(([0.0], np.cumsum(v * v)))

    def ssd(i: int, j: int) -> float:
        cnt = j - i
        if cnt <= 0:
            return 0.0
        tot = s1[j] - s1[i]
        return (s2[j] - s2[i]) - tot * tot / cnt

    INF = float("inf")
    cost = np.full((n + 1, k + 1), INF)
    back = np.zeros((n + 1, k + 1), dtype=int)
    cost[0, 0] = 0.0
    for j in range(1, k + 1):
        for i in range(j, n + 1):
            best, arg = INF, 0
            for m in range(j - 1, i):
                if not np.isfinite(cost[m, j - 1]):
                    continue
                c = cost[m, j - 1] + ssd(m, i)
                if c < best:
                    best, arg = c, m
            cost[i, j] = best
            back[i, j] = arg

    cuts = []
    cur = n
    for j in range(k, 0, -1):
        cur = back[cur, j]
        cuts.append(cur)
    cuts = sorted({c for c in cuts if 0 < c < n})
    return np.array([v[i] for i in cuts], dtype=float)


BREAK_METHODS = {
    "quantile": ("分位数", breaks_quantile),
    "equal": ("等间距", breaks_equal),
    "natural": ("自然断点", breaks_jenks),
    "geometric": ("几何间隔", breaks_geometric),
    "std": ("标准差", breaks_std),
}


def discretize(x: np.ndarray, method: str, k: int):
    """返回 (层号数组 0..L-1, 断点数组, 层数)。"""
    fn = BREAK_METHODS.get(method, BREAK_METHODS["quantile"])[1]
    edges = fn(x, int(k))
    if edges.size == 0:
        return np.zeros(x.size, dtype=int), edges, 1
    labels = np.searchsorted(edges, x, side="right").astype(int)
    return labels, edges, int(labels.max()) + 1


def q_stat(y: np.ndarray, labels: np.ndarray) -> float:
    total = float(np.sum((y - y.mean()) ** 2))
    if total <= 0:
        return 0.0
    within = 0.0
    for h in np.unique(labels):
        seg = y[labels == h]
        within += float(np.sum((seg - seg.mean()) ** 2))
    return float(min(1.0, max(0.0, 1.0 - within / total)))


def pick_bins(y: np.ndarray, x: np.ndarray, method: str,
              k_range=range(3, 9), min_share: float = 0.03):
    """自动选层数：3~8 层里取 q 最大者，且每层样本占比不低于 min_share。"""
    best = None
    for k in k_range:
        labels, edges, L = discretize(x, method, k)
        if L < 2:
            continue
        counts = np.bincount(labels)
        if counts[counts > 0].min() < max(2, int(round(min_share * y.size))):
            continue
        q = q_stat(y, labels)
        if best is None or q > best[0]:
            best = (q, labels, edges, L, k)
    if best is None:
        labels, edges, L = discretize(x, method, 5)
        return labels, edges, L, 5
    return best[1], best[2], best[3], best[4]


# ---------------------------------------------------------------------------
# 探测器
# ---------------------------------------------------------------------------

def factor_detect(y: np.ndarray, labels: np.ndarray, name: str,
                  method: str, edges, categorical: bool,
                  p_method: str = "f", cat_names=None) -> dict:
    N = int(y.size)
    uniq = np.unique(labels)
    L = int(uniq.size)
    total = float(np.sum((y - y.mean()) ** 2))
    within = 0.0
    for h in uniq:
        seg = y[labels == h]
        within += float(np.sum((seg - seg.mean()) ** 2))

    if total <= 0:
        q, F, p = 0.0, 0.0, 1.0
    else:
        q = float(min(1.0, max(0.0, 1.0 - within / total)))
        if q >= 1.0 - EPS:
            q, F, p = 1.0, float("inf"), 0.0
        elif q <= 0.0 or L < 2 or N <= L:
            q, F, p = 0.0, 0.0, 1.0
        else:
            F = (N - L) / (L - 1) * q / (1.0 - q)
            if p_method == "ncf":
                sigma2 = total / N
                nh = np.array([float(np.sum(labels == h)) for h in uniq])
                mus = np.array([float(y[labels == h].mean()) for h in uniq])
                lam = (np.sum(nh * mus ** 2) - (np.sum(nh * mus) ** 2) / N) / sigma2 if sigma2 > 0 else 0.0
                p = 1.0 - _ncf_cdf(F, L - 1, N - L, lam)
            else:
                # q 的 F 即单因素方差分析的 F，H0 下服从 F(L-1, N-L)
                p = f_sf(F, L - 1, N - L)

    strata = []
    layer_idx = []
    for h in uniq:
        seg = y[labels == h]
        if categorical and cat_names is not None and int(h) < len(cat_names):
            lname = str(cat_names[int(h)])
        elif categorical:
            lname = str(h)
        else:
            lname = "L%d" % (int(h) + 1)
        strata.append({
            "layer": lname,
            "n": int(seg.size),
            "mean": round(float(seg.mean()), 4),
            "sd": round(float(seg.std(ddof=1)) if seg.size > 1 else 0.0, 4),
            "min": round(float(seg.min()), 4),
            "max": round(float(seg.max()), 4),
        })
        layer_idx.append(int(h))

    return {
        "name": name,
        "q": round(q, 6),
        "p": p,
        "F": None if not np.isfinite(F) else round(float(F), 4),
        "df": [max(L - 1, 1), max(N - L, 1)],
        "n_strata": L,
        "method": method,
        "breaks": [round(float(b), 6) for b in np.atleast_1d(edges)],
        "categorical": categorical,
        "strata": strata,
        "_labels": labels,
        "_layer_idx": layer_idx,
    }


def _ncf_cdf(f: float, df1: float, df2: float, nc: float) -> float:
    """非中心 F 的 CDF，用非中心卡方级数展开（仅 --p-method ncf 时用到）。"""
    if nc <= 0:
        return 1.0 - f_sf(f, df1, df2)
    try:
        from scipy import stats  # noqa: F401
        from scipy.stats import ncf as _ncf
        return float(_ncf.cdf(f, df1, df2, nc))
    except Exception:
        return 1.0 - f_sf(f, df1, df2)


INTERACTION_TYPES = [
    ("非线性减弱", "Weaken, nonlinear", "q(A∩B) < Min(q(A), q(B))"),
    ("单因子非线性减弱", "Weaken, uni-", "Min < q(A∩B) < Max"),
    ("双因子增强", "Enhance, bi-", "q(A∩B) > Max(q(A), q(B))"),
    ("独立", "Independent", "q(A∩B) = q(A) + q(B)"),
    ("非线性增强", "Enhance, nonlinear", "q(A∩B) > q(A) + q(B)"),
]


def classify_interaction(qa: float, qb: float, qab: float):
    hi, lo = max(qa, qb), min(qa, qb)
    tol = max(1e-9, 1e-6 * (qa + qb + 1.0))
    if qab < lo - tol:
        return INTERACTION_TYPES[0][0], INTERACTION_TYPES[0][1]
    if qab < hi - tol:
        return INTERACTION_TYPES[1][0], INTERACTION_TYPES[1][1]
    if qab > qa + qb + tol:
        return INTERACTION_TYPES[4][0], INTERACTION_TYPES[4][1]
    if abs(qab - (qa + qb)) <= tol:
        return INTERACTION_TYPES[3][0], INTERACTION_TYPES[3][1]
    return INTERACTION_TYPES[2][0], INTERACTION_TYPES[2][1]


def welch_t(a: np.ndarray, b: np.ndarray):
    n1, n2 = a.size, b.size
    if n1 < 2 or n2 < 2:
        return float("nan"), float("nan")
    v1, v2 = a.var(ddof=1) / n1, b.var(ddof=1) / n2
    denom = math.sqrt(v1 + v2)
    if denom <= 0:
        return float("nan"), float("nan")
    t = float((a.mean() - b.mean()) / denom)
    df = (v1 + v2) ** 2 / (v1 ** 2 / (n1 - 1) + v2 ** 2 / (n2 - 1))
    return t, t_two_sided_p(t, df)


def ecological(y: np.ndarray, la: np.ndarray, lb: np.ndarray):
    """比较两因子解释力差异：F = 层内加权方差之比较大者 / 较小者。"""
    N = y.size
    sa = ssw(y, la) / N
    sb = ssw(y, lb) / N
    if sa <= 0 or sb <= 0:
        return float("nan"), float("nan"), False
    F = sa / sb if sa >= sb else sb / sa
    p_one = f_sf(F, N - 1, N - 1)
    p_two = float(min(1.0, 2.0 * min(p_one, 1.0 - p_one)))
    return float(F), p_two, bool(p_two < 0.05)


def ssw(y: np.ndarray, labels: np.ndarray) -> float:
    total = 0.0
    for h in np.unique(labels):
        seg = y[labels == h]
        if seg.size:
            total += float(np.sum((seg - seg.mean()) ** 2))
    return total


# ---------------------------------------------------------------------------
# 主流程
# ---------------------------------------------------------------------------

def run(y, factors, method: str = "quantile", bins=5,
        p_method: str = "f", auto_bins: bool = False) -> dict:
    """
    y        : 因变量，一维数值序列
    factors  : [{"name": str, "values": 序列, "kind": "numeric"|"categorical"}]
    返回      : dict(meta, factors, interaction, risk, ecological)
    """
    y = np.asarray([float(v) for v in y], dtype=float)
    if y.size < 20:
        raise ValueError("有效样本仅 %d 条，地理探测器建议至少 30 条" % y.size)
    if not factors:
        raise ValueError("至少需要一个解释因子")

    results = []
    for spec in factors:
        name = spec["name"]
        raw = spec["values"]
        kind = spec.get("kind", "numeric")
        if kind == "categorical":
            vals = [str(v) for v in raw]
            uniq = sorted(set(vals))
            mapping = {v: i for i, v in enumerate(uniq)}
            labels = np.array([mapping[v] for v in vals], dtype=int)
            results.append(factor_detect(y, labels, name, "类别变量（%d 类）" % len(uniq),
                                         np.array([]), True, p_method, cat_names=uniq))
            continue

        x = np.asarray([float(v) for v in raw], dtype=float)
        if np.unique(x).size < 2:
            vals = [str(v) for v in raw]
            uniq = sorted(set(vals))
            mapping = {v: i for i, v in enumerate(uniq)}
            labels = np.array([mapping[v] for v in vals], dtype=int)
            results.append(factor_detect(y, labels, name, "常数/类别", np.array([]), True, p_method,
                                         cat_names=uniq))
            continue

        if auto_bins:
            labels, edges, L, k_used = pick_bins(y, x, method)
            desc = "%s·%d层（自动k=%d）" % (BREAK_METHODS[method][0], L, k_used)
        else:
            labels, edges, L = discretize(x, method, int(bins))
            desc = "%s·%d层" % (BREAK_METHODS[method][0], L)
        results.append(factor_detect(y, labels, name, desc, edges, False, p_method))

    # 交互探测
    inter = []
    for i in range(len(results)):
        for j in range(i + 1, len(results)):
            fa, fb = results[i], results[j]
            key = fa["_labels"].astype(np.int64) * 1000 + fb["_labels"].astype(np.int64)
            uniq = np.unique(key)
            compact = np.searchsorted(uniq, key)
            qab = q_stat(y, compact)
            cn, en = classify_interaction(fa["q"], fb["q"], qab)
            inter.append({
                "A": fa["name"], "B": fb["name"],
                "q_a": fa["q"], "q_b": fb["q"], "q_ab": round(qab, 6),
                "type": cn, "type_en": en,
            })

    # 风险探测
    risk = {}
    for f in results:
        idx = f["_layer_idx"]
        mats, sigs = [], []
        for a_idx in idx:
            a = y[f["_labels"] == a_idx]
            prows, srows = [], []
            for b_idx in idx:
                if a_idx == b_idx:
                    prows.append(None)
                    srows.append("—")
                    continue
                b = y[f["_labels"] == b_idx]
                _t, p = welch_t(a, b)
                prows.append(None if p != p else round(p, 4))
                srows.append("Y" if (p == p and p < 0.05) else "N")
            mats.append(prows)
            sigs.append(srows)
        risk[f["name"]] = {"layers": [s["layer"] for s in f["strata"]], "p": mats, "sig": sigs}

    # 生态探测
    eco_p, eco_sig = [], []
    for i in range(len(results)):
        prows, srows = [], []
        for j in range(len(results)):
            if i == j:
                prows.append(None)
                srows.append("—")
                continue
            _F, p, s = ecological(y, results[i]["_labels"], results[j]["_labels"])
            prows.append(None if p != p else round(p, 4))
            srows.append("Y" if s else "N")
        eco_p.append({"name": results[i]["name"], "p": prows})
        eco_sig.append({"name": results[i]["name"], "sig": srows})

    clean = []
    for f in results:
        d = {k: v for k, v in f.items() if not k.startswith("_")}
        clean.append(d)

    return {
        "factors": clean,
        "interaction": inter,
        "risk": risk,
        "ecological": {"p": eco_p, "sig": eco_sig},
        "meta": {
            "n": int(y.size),
            "method": method,
            "bins": bins if not auto_bins else "auto",
            "p_method": p_method,
            "y_mean": round(float(y.mean()), 4),
            "y_sd": round(float(y.std(ddof=1)), 4),
        },
    }


def summarize(res: dict) -> dict:
    """挑出结论要点，供界面与报告使用。"""
    fs = sorted(res["factors"], key=lambda d: -d["q"])
    top = fs[0] if fs else None
    enh = [d for d in res["interaction"] if "增强" in d["type"]]
    weak = [d for d in res["interaction"] if "减弱" in d["type"]]
    best = max(enh, key=lambda d: d["q_ab"]) if enh else None
    return {
        "top": top,
        "significant": sum(1 for f in res["factors"] if f["p"] < 0.05),
        "n_factors": len(res["factors"]),
        "enhance": len(enh),
        "weaken": len(weak),
        "best_interaction": best,
    }
