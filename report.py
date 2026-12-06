# -*- coding: utf-8 -*-
"""把分析结果渲染成一份自包含的 HTML 报告（纯 HTML/CSS，不依赖绘图库）。"""

from __future__ import annotations

import datetime
import html

CSS = """
:root{--ink:#1b2431;--muted:#6a7684;--line:#e2e7ec;--bg:#f5f7f9;--accent:#2f5d8a;--ok:#2c6b45;}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--ink);
 font-family:"Microsoft YaHei","PingFang SC",-apple-system,"Segoe UI",sans-serif;line-height:1.65}
.wrap{max-width:980px;margin:0 auto;padding:34px 20px 60px}
header{background:linear-gradient(135deg,#2f5d8a,#1f3f61);color:#fff;border-radius:14px;padding:25px 28px}
header h1{margin:0 0 6px;font-size:24px;letter-spacing:.4px}
header .sub{opacity:.85;font-size:13px}
.meta{display:grid;grid-template-columns:repeat(auto-fit,minmax(180px,1fr));gap:9px;margin-top:15px;font-size:12.5px}
.meta div{background:rgba(255,255,255,.13);border-radius:7px;padding:7px 11px}
.card{background:#fff;border:1px solid var(--line);border-radius:12px;padding:20px 22px;margin:16px 0}
.card h2{margin:0 0 3px;font-size:16.5px;color:var(--accent)}
.hint{color:var(--muted);font-size:12.5px;margin:0 0 13px}
table{width:100%;border-collapse:collapse;font-size:13px;margin:6px 0}
th,td{padding:7px 9px;border-bottom:1px solid var(--line);text-align:left}
th{background:#eff3f6;font-size:12.5px;color:#38465a;font-weight:600}
tbody tr:hover{background:#fafbfc}
td.num{font-variant-numeric:tabular-nums}
.bar{display:inline-block;height:8px;border-radius:4px;background:linear-gradient(90deg,#4a86b8,#2f5d8a);vertical-align:middle;margin-right:7px}
.bar.off{background:#c3cad2}
.kpis{display:grid;grid-template-columns:repeat(auto-fit,minmax(140px,1fr));gap:11px;margin-bottom:12px}
.kpi{background:#f7f9fb;border:1px solid var(--line);border-radius:9px;padding:12px 14px}
.kpi .l{font-size:11.5px;color:var(--muted)}
.kpi .v{font-size:20px;font-weight:650;color:var(--accent);margin-top:1px}
.kpi .s{font-size:11.5px;color:var(--muted)}
ul.find{margin:4px 0 0;padding-left:19px;font-size:13.5px}
ul.find li{margin:5px 0}
.badge{display:inline-block;padding:1px 8px;border-radius:20px;font-size:11.5px;font-weight:600}
.b-enh{background:#e6f2ea;color:#2c6b45}
.b-ind{background:#eef0f3;color:#5b6470}
.b-wk{background:#fbeee9;color:#9a4632}
footer{color:var(--muted);font-size:11.5px;text-align:center;margin-top:24px;line-height:1.9}
code{background:#eef1f4;padding:1px 5px;border-radius:4px;font-size:11.5px}
"""


def _star(p) -> str:
    try:
        p = float(p)
    except (TypeError, ValueError):
        return "—"
    if p != p:
        return "—"
    if p < 0.001:
        return "***"
    if p < 0.01:
        return "**"
    if p < 0.05:
        return "*"
    return "n.s."


def _fmt_p(p) -> str:
    if p is None:
        return "—"
    try:
        p = float(p)
    except (TypeError, ValueError):
        return "—"
    if p != p:
        return "—"
    return "< 0.001" if p < 0.001 else "%.4f" % p


def _badge(t: str) -> str:
    cls = "b-enh" if "增强" in t else ("b-wk" if "减弱" in t else "b-ind")
    return '<span class="badge %s">%s</span>' % (cls, html.escape(t))


def build_html(res: dict, title: str = "地理探测器分析报告",
               source: str = "", extra_meta: dict | None = None) -> str:
    m = res["meta"]
    fs = sorted(res["factors"], key=lambda d: -d["q"])
    top = fs[0]
    enh = [d for d in res["interaction"] if "增强" in d["type"]]
    weak = [d for d in res["interaction"] if "减弱" in d["type"]]
    indep = [d for d in res["interaction"] if d["type"] == "独立"]
    n_sig = sum(1 for f in res["factors"] if f["p"] < 0.05)
    qmax = max(f["q"] for f in fs) or 1.0

    e = html.escape
    h = []
    h.append("<!doctype html><html lang=\"zh-CN\"><head><meta charset=\"utf-8\">")
    h.append('<meta name="viewport" content="width=device-width,initial-scale=1">')
    h.append("<title>%s</title><style>%s</style></head><body><div class=\"wrap\">" % (e(title), CSS))

    h.append("<header><h1>%s</h1>" % e(title))
    h.append('<div class="sub">地理探测器 GeoDetector · 因子探测 / 交互探测 / 风险探测 / 生态探测</div>')
    h.append('<div class="meta">')
    h.append("<div>数据来源：%s</div>" % e(source or "—"))
    h.append("<div>有效样本：<b>%d</b></div>" % m["n"])
    h.append("<div>离散化：%s</div>" % e(str(m["bins"]) if m["bins"] != "auto" else "自动选层数"))
    h.append("<div>生成时间：%s</div>" % datetime.datetime.now().strftime("%Y-%m-%d %H:%M"))
    h.append("</div></header>")

    # 结论摘要
    h.append('<section class="card"><h2>结论摘要</h2>')
    h.append('<p class="hint">依据 q 值与显著性自动生成，可直接用于报告的分析结论部分。</p>')
    h.append('<div class="kpis">')
    h.append('<div class="kpi"><div class="l">主导因子</div><div class="v">%s</div>'
             '<div class="s">q = %.4f</div></div>' % (e(top["name"]), top["q"]))
    h.append('<div class="kpi"><div class="l">显著因子</div><div class="v">%d / %d</div>'
             '<div class="s">p &lt; 0.05</div></div>' % (n_sig, len(fs)))
    h.append('<div class="kpi"><div class="l">增强型交互</div><div class="v">%d / %d</div>'
             '<div class="s">叠加后解释力上升</div></div>' % (len(enh), len(res["interaction"])))
    h.append("</div><ul class=\"find\">")
    h.append("<li><b>%s</b> 的 q 值最高（%.4f，%s），是空间分异的主导因子。</li>"
             % (e(top["name"]), top["q"], _star(top["p"])))
    for f in fs[1:3]:
        h.append("<li><b>%s</b>：q = %.4f（%s），解释力次之。</li>" % (e(f["name"]), f["q"], _star(f["p"])))
    if enh:
        b = max(enh, key=lambda d: d["q_ab"])
        h.append("<li>最强交互为 <b>%s ∩ %s</b>：q(A)=%.4f、q(B)=%.4f，叠加后 q=%.4f，属<b>%s</b>。</li>"
                 % (e(b["A"]), e(b["B"]), b["q_a"], b["q_b"], b["q_ab"], e(b["type"])))
    if weak:
        h.append("<li>存在 %d 组减弱型交互，说明部分因子叠加后信息重叠、解释力被稀释。</li>" % len(weak))
    if indep:
        h.append("<li>%d 组因子相互独立（q(A∩B) ≈ q(A)+q(B)），可视为并列的独立驱动。</li>" % len(indep))
    h.append("</ul></section>")

    # 因子探测
    h.append('<section class="card"><h2>一、因子探测</h2>')
    h.append('<p class="hint">q ∈ [0,1] 表示该因子解释了因变量空间分异的比例；p 值来自 F 检验。</p>')
    h.append("<table><thead><tr><th>因子</th><th>q 值</th><th>解释力</th><th>p 值</th>"
             "<th>F</th><th>分层数</th><th>离散化</th><th>显著性</th></tr></thead><tbody>")
    for f in fs:
        w = max(2.0, 78.0 * f["q"] / qmax)
        off = "" if f["p"] < 0.05 else " off"
        fstr = "∞" if f["F"] is None else "%.3f" % f["F"]
        h.append("<tr><td><b>%s</b></td><td class=\"num\">%.4f</td>"
                 "<td><span class=\"bar%s\" style=\"width:%.0fpx\"></span></td>"
                 "<td class=\"num\">%s</td><td class=\"num\">%s</td><td>%d</td><td>%s</td><td>%s</td></tr>"
                 % (e(f["name"]), f["q"], off, w, _fmt_p(f["p"]), fstr, f["n_strata"],
                    e(f["method"]), _star(f["p"])))
    h.append("</tbody></table></section>")

    # 交互探测
    h.append('<section class="card"><h2>二、交互探测</h2>')
    h.append('<p class="hint">比较 q(A∩B) 与 q(A)、q(B)：增强表示两因子协同，减弱表示信息重叠。'
             '叠加单元样本偏少时 q(A∩B) 会被轻微高估，判读请结合分层样本量。</p>')
    h.append("<table><thead><tr><th>A ∩ B</th><th>q(A)</th><th>q(B)</th><th>q(A∩B)</th>"
             "<th>交互类型</th><th>判据</th></tr></thead><tbody>")
    for d in res["interaction"]:
        rule = {"非线性减弱": "q(A∩B) &lt; Min", "单因子非线性减弱": "Min &lt; q(A∩B) &lt; Max",
                "双因子增强": "q(A∩B) &gt; Max", "独立": "q(A∩B) = q(A)+q(B)",
                "非线性增强": "q(A∩B) &gt; q(A)+q(B)"}.get(d["type"], "")
        h.append("<tr><td><b>%s ∩ %s</b></td><td class=\"num\">%.4f</td><td class=\"num\">%.4f</td>"
                 "<td class=\"num\"><b>%.4f</b></td><td>%s</td><td style=\"color:#6a7684\">%s</td></tr>"
                 % (e(d["A"]), e(d["B"]), d["q_a"], d["q_b"], d["q_ab"], _badge(d["type"]), rule))
    h.append("</tbody></table></section>")

    # 风险探测（主导因子）
    h.append('<section class="card"><h2>三、风险探测</h2>')
    h.append('<p class="hint">主导因子 <b>%s</b> 各分层的因变量统计量；下方矩阵为两两 t 检验（Y = 差异显著）。</p>'
             % e(top["name"]))
    h.append("<table><thead><tr><th>层</th><th>样本数</th><th>均值</th><th>标准差</th>"
             "<th>最小</th><th>最大</th></tr></thead><tbody>")
    strata = top["strata"]
    if len(strata) > 40:
        h.append("<!-- 分层过多，仅展示前 40 层 -->")
        strata = strata[:40]
    for s in strata:
        h.append("<tr><td>%s</td><td class=\"num\">%d</td><td class=\"num\"><b>%.4f</b></td>"
                 "<td class=\"num\">%.4f</td><td class=\"num\">%.4f</td><td class=\"num\">%.4f</td></tr>"
                 % (e(str(s["layer"])), s["n"], s["mean"], s["sd"], s["min"], s["max"]))
    h.append("</tbody></table>")
    if len(top["strata"]) > 40:
        h.append('<p class="hint">该因子共 %d 层，上表仅列出前 40 层。</p>' % len(top["strata"]))

    rk = res["risk"][top["name"]]
    if len(rk["layers"]) > 30:
        # 层数过多时两两检验矩阵既无意义也极大，直接省略
        h.append('<p class="hint">分层数 %d 过多，两两 t 检验矩阵已省略。</p>' % len(rk["layers"]))
    else:
        h.append("<table><thead><tr><th></th>%s</tr></thead><tbody>"
                 % "".join("<th>%s</th>" % e(str(l)) for l in rk["layers"]))
        for i, l in enumerate(rk["layers"]):
            cells = "".join("<td class=\"num\" style=\"text-align:center\">%s</td>" % v for v in rk["sig"][i])
            h.append("<tr><td><b>%s</b></td>%s</tr>" % (e(str(l)), cells))
        h.append("</tbody></table>")
    h.append("</section>")

    # 生态探测
    h.append('<section class="card"><h2>四、生态探测</h2>')
    h.append('<p class="hint">检验两因子解释力差异是否显著：Y = 差异显著，N = 不显著。</p>')
    names = [r["name"] for r in res["ecological"]["sig"]]
    h.append("<table><thead><tr><th></th>%s</tr></thead><tbody>"
             % "".join("<th>%s</th>" % e(n) for n in names))
    for row in res["ecological"]["sig"]:
        cells = "".join("<td style=\"text-align:center\">%s</td>" % v for v in row["sig"])
        h.append("<tr><td><b>%s</b></td>%s</tr>" % (e(row["name"]), cells))
    h.append("</tbody></table></section>")

    h.append("<footer>方法出处：王劲峰, 徐成东. 地理探测器：原理与展望. 地理学报, 2017, 72(1): 116-134.<br>"
             "本报告由 QGIS 插件 <code>GeoDetector 地理探测器</code> 生成 · "
             "q 值基于方差分解 · 显著性检验：%s</footer>"
             % e("单因素方差分析 F 检验" if m.get("p_method") == "f" else "非中心 F 检验"))
    h.append("</div></body></html>")
    return "".join(h)
