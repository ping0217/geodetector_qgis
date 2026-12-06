# -*- coding: utf-8 -*-
"""地理探测器插件主界面：选数据 → 选变量 → 跑分析 → 看结果 / 导出报告。

界面文字通过 ``i18n.L`` 提供中英两份，按 QGIS 界面语言自动切换。
"""

from __future__ import annotations

import csv
import io
import os
import tempfile
import traceback

from qgis.core import QgsMapLayer, QgsProject, QgsWkbTypes
from qgis.PyQt.QtCore import Qt, QUrl
from qgis.PyQt.QtGui import QDesktopServices
from qgis.PyQt.QtWidgets import (
    QAbstractItemView, QApplication, QCheckBox, QComboBox, QDialog, QFileDialog,
    QFormLayout, QGroupBox, QHBoxLayout, QHeaderView, QLabel, QLineEdit,
    QListWidget, QListWidgetItem, QMessageBox, QPushButton, QRadioButton,
    QSpinBox, QTableWidget, QTableWidgetItem, QTabWidget, QTextEdit,
    QVBoxLayout, QWidget,
)

from . import core, report
from .i18n import L, is_english, method_desc

# 离散化方法 key → 英文名（中文名由 core.BREAK_METHODS 提供）
METHOD_EN = {
    "quantile": "Quantile",
    "equal": "Equal interval",
    "natural": "Natural breaks",
    "geometric": "Geometric interval",
    "std": "Std deviation",
}


# ---------------------------------------------------------------------------
# 小工具
# ---------------------------------------------------------------------------

def _is_numeric_field(field) -> bool:
    """QgsField 是否为数值型（含"文本存数字"的兜底判断）。"""
    name = field.name()
    try:
        from qgis.PyQt.QtCore import QVariant
        t = field.type()
        if t in (QVariant.Int, QVariant.UInt, QVariant.LongLong, QVariant.ULongLong, QVariant.Double):
            return True
        if t == QVariant.String:
            return None  # 需要看具体值
    except Exception:
        return False
    return None if "string" in str(field.type()).lower() else False


class NumericItem(QTableWidgetItem):
    """按数值而非字符串排序的表格单元。"""

    def __init__(self, text, value):
        super(NumericItem, self).__init__(text)
        self._value = value

    def __lt__(self, other):
        try:
            return float(self._value) < float(other._value)
        except Exception:
            return super(NumericItem, self).__lt__(other)


def to_float(v):
    if v is None:
        return None
    if isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        return float(v)
    s = str(v).strip().replace(",", "")
    if s == "" or s.lower() in ("na", "nan", "null", "none", "-", "—"):
        return None
    try:
        return float(s)
    except ValueError:
        return None


def read_csv_file(path):
    """读 CSV/TSV，返回 (表头, 行列表[dict])。自动识别编码与分隔符。"""
    text = None
    for enc in ("utf-8-sig", "utf-8", "gbk", "gb18030"):
        try:
            with io.open(path, "r", encoding=enc, newline="") as f:
                text = f.read()
            break
        except UnicodeDecodeError:
            continue
    if text is None:
        raise ValueError(L("无法识别文件编码，请另存为 UTF-8 或 GBK",
                           "Cannot detect the file encoding; please save it as UTF-8"))

    first = text.splitlines()[0] if text.splitlines() else ""
    delim = ","
    if first.count("\t") > first.count(","):
        delim = "\t"
    elif first.count(";") > first.count(","):
        delim = ";"

    reader = csv.DictReader(io.StringIO(text), delimiter=delim)
    rows = [{(k or "").strip(): v for k, v in r.items()} for r in reader]
    header = [(k or "").strip() for k in (reader.fieldnames or [])]
    if not header:
        raise ValueError(L("CSV 没有表头", "The CSV file has no header row"))
    return header, rows


# ---------------------------------------------------------------------------
# 主对话框
# ---------------------------------------------------------------------------

class GeodetectorDialog(QDialog):

    def __init__(self, iface, parent=None):
        super().__init__(parent or iface.mainWindow())
        self.iface = iface
        self._result = None
        self._source_desc = ""
        self._csv_cache = None
        self._all_fields = []
        self._numeric_fields = []
        self._build_ui()
        self._refresh_layers()

    # ---------------- 界面 ----------------

    def _build_ui(self):
        self.setWindowTitle(L("地理探测器 GeoDetector", "GeoDetector"))
        self.resize(940, 760)

        root = QVBoxLayout(self)
        root.setSpacing(9)

        # 数据源
        src_box = QGroupBox(L("① 数据源", "① Data source"))
        src_layout = QVBoxLayout(src_box)

        row1 = QHBoxLayout()
        self.rb_layer = QRadioButton(L("QGIS 图层", "QGIS layer"))
        self.rb_layer.setChecked(True)
        self.rbtn_csv = QRadioButton(L("CSV 文件", "CSV file"))
        row1.addWidget(self.rb_layer)
        row1.addWidget(self.rbtn_csv)
        row1.addStretch(1)
        self.rb_layer.toggled.connect(self._on_source_changed)
        src_layout.addLayout(row1)

        row2 = QHBoxLayout()
        self.layer_combo = QComboBox()
        self.layer_combo.setMinimumWidth(320)
        self.layer_combo.currentIndexChanged.connect(self._on_layer_changed)
        self.btn_refresh = QPushButton(L("刷新图层", "Refresh layers"))
        self.btn_refresh.clicked.connect(self._refresh_layers)
        row2.addWidget(self.layer_combo, 1)
        row2.addWidget(self.btn_refresh)
        src_layout.addLayout(row2)

        row3 = QHBoxLayout()
        self.csv_edit = QLineEdit()
        self.csv_edit.setPlaceholderText(L("选择 CSV / TSV 文件…", "Choose a CSV / TSV file…"))
        self.btn_browse = QPushButton(L("浏览…", "Browse…"))
        self.btn_browse.clicked.connect(self._browse_csv)
        row3.addWidget(self.csv_edit, 1)
        row3.addWidget(self.btn_browse)
        src_layout.addLayout(row3)

        self.chk_selected = QCheckBox(L("仅使用图层中选中的要素", "Use only the selected features"))
        src_layout.addWidget(self.chk_selected)
        root.addWidget(src_box)

        # 变量
        var_box = QGroupBox(L("② 变量", "② Variables"))
        var_layout = QVBoxLayout(var_box)

        f1 = QHBoxLayout()
        f1.addWidget(QLabel(L("因变量 Y：", "Dependent variable Y:")))
        self.y_combo = QComboBox()
        self.y_combo.setMinimumWidth(240)
        self.y_combo.currentTextChanged.connect(self._rebuild_x)
        f1.addWidget(self.y_combo, 2)
        f1.addStretch(1)
        f1.addWidget(QLabel(L("（必须是数值字段）", "(numeric field required)")))
        var_layout.addLayout(f1)

        f2 = QHBoxLayout()
        left = QVBoxLayout()
        left.addWidget(QLabel(L("解释因子 X（可多选，Ctrl/Shift 多选）：",
                                "Explanatory factors X (multi-select with Ctrl / Shift):")))
        self.x_list = QListWidget()
        self.x_list.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.x_list.setMinimumHeight(152)
        self.x_list.setStyleSheet("QListWidget::item{padding:2px 5px;}")
        left.addWidget(self.x_list)
        var_layout.addLayout(f2)
        f2.addLayout(left, 1)

        btns = QVBoxLayout()
        btns.addStretch(1)
        self.btn_all = QPushButton(L("全选", "Select all"))
        self.btn_all.clicked.connect(self.x_list.selectAll)
        self.btn_none = QPushButton(L("清空", "Clear"))
        self.btn_none.clicked.connect(self.x_list.clearSelection)
        btns.addWidget(self.btn_all)
        btns.addWidget(self.btn_none)
        btns.addStretch(1)
        f2.addLayout(btns)
        root.addWidget(var_box)

        # 参数
        par_box = QGroupBox(L("③ 参数", "③ Parameters"))
        par_layout = QHBoxLayout(par_box)

        self.method_combo = QComboBox()
        for key, (label, _fn) in core.BREAK_METHODS.items():
            self.method_combo.addItem(L(label, METHOD_EN.get(key, label)), key)
        self.method_combo.setCurrentIndex(0)
        self.method_combo.setToolTip(L(
            "连续因子必须先离散化：分位数最稳，自然断点照顾分布聚集，"
            "几何间隔适合倍数增长的量",
            "Continuous factors must be discretized first: quantile is the most "
            "stable, natural breaks follow clustered distributions, geometric "
            "intervals suit multiplicative growth"))

        self.bins_spin = QSpinBox()
        self.bins_spin.setRange(2, 12)
        self.bins_spin.setValue(5)
        self.bins_spin.setToolTip(L(
            "分层数越多，层内样本越少；建议每层不少于 5% 样本",
            "More strata means fewer samples per stratum; keep at least about "
            "5% of the samples in each stratum"))

        self.chk_auto = QCheckBox(L("自动选层数（3–8 层中取 q 最大）",
                                    "Auto strata (3-8, keep the largest q)"))
        self.chk_auto.toggled.connect(lambda on: self.bins_spin.setEnabled(not on))

        self.p_combo = QComboBox()
        self.p_combo.addItem(L("F 检验（推荐）", "F test (recommended)"), "f")
        self.p_combo.addItem(L("非中心 F（偏保守）", "Noncentral F (conservative)"), "ncf")
        self.p_combo.setToolTip(L(
            "q 的显著性检验方式；两者 q 值相同，只是 p 值算法不同",
            "Significance test for q; the q value is identical, only the "
            "p-value method differs"))

        pl = QFormLayout()
        pl.addRow(L("连续因子离散化：", "Discretization:"), self.method_combo)
        pl.addRow(L("显著性检验：", "Significance test:"), self.p_combo)
        par_layout.addLayout(pl, 3)

        pr = QFormLayout()
        bins_row = QHBoxLayout()
        bins_row.addWidget(self.bins_spin)
        bins_row.addWidget(self.chk_auto)
        bins_row.addStretch(1)
        pr.addRow(L("分层数：", "Number of strata:"), bins_row)
        par_layout.addLayout(pr, 2)
        root.addWidget(par_box)

        # 操作按钮
        act = QHBoxLayout()
        self.btn_run = QPushButton(L("运行分析", "Run analysis"))
        self.btn_run.setMinimumHeight(34)
        self.btn_run.setStyleSheet(
            "QPushButton{background:#2f5d8a;color:#fff;border-radius:5px;font-weight:600;padding:4px 18px}"
            "QPushButton:hover{background:#3a6f9f}")
        self.btn_run.clicked.connect(self._on_run)
        self.btn_export = QPushButton(L("导出 HTML 报告", "Export HTML report"))
        self.btn_export.setMinimumHeight(34)
        self.btn_export.clicked.connect(self._on_export)
        self.btn_export.setEnabled(False)
        btn_close = QPushButton(L("关闭", "Close"))
        btn_close.clicked.connect(self.reject)
        act.addWidget(self.btn_run)
        act.addWidget(self.btn_export)
        act.addStretch(1)
        act.addWidget(btn_close)
        root.addLayout(act)

        self.status = QLabel(L("选择图层与变量后点击「运行分析」",
                               "Select a layer and variables, then click Run analysis"))
        self.status.setStyleSheet("color:#5b6470;font-size:12px")
        root.addWidget(self.status)

        # 结果
        self.tabs = QTabWidget()
        self.t_factor = self._make_table([
            L("因子", "Factor"), L("q 值", "q"), L("p 值", "p"), "F",
            L("分层数", "Strata"), L("离散化", "Method"), L("显著性", "Significance"),
        ])
        self.t_inter = self._make_table([
            "A ∩ B", "q(A)", "q(B)", "q(A∩B)", L("交互类型", "Interaction type"),
        ])
        self.t_eco = self._make_table([])
        self.t_log = QTextEdit()
        self.t_log.setReadOnly(True)
        self.t_log.setStyleSheet("font-family:Consolas,monospace;font-size:12px")

        risk_widget = QWidget()
        rv = QVBoxLayout(risk_widget)
        rv.setContentsMargins(0, 4, 0, 0)
        rh = QHBoxLayout()
        rh.addWidget(QLabel(L("查看因子：", "Factor:")))
        self.risk_combo = QComboBox()
        self.risk_combo.setMinimumWidth(200)
        self.risk_combo.currentIndexChanged.connect(self._fill_risk)
        rh.addWidget(self.risk_combo)
        rh.addStretch(1)
        rv.addLayout(rh)
        self.t_risk = self._make_table([
            L("层", "Stratum"), L("样本数", "N"), L("均值", "Mean"),
            L("标准差", "SD"), L("最小", "Min"), L("最大", "Max"),
        ])
        rv.addWidget(self.t_risk)
        rv.addWidget(QLabel(L("两两 t 检验（Y = 均值差异显著，p < 0.05）：",
                              "Pairwise t test (Y = significantly different means, p < 0.05):")))
        self.t_risk_sig = self._make_table([])
        rv.addWidget(self.t_risk_sig)

        self.tabs.addTab(self.t_factor, L("因子探测", "Factor detector"))
        self.tabs.addTab(self.t_inter, L("交互探测", "Interaction detector"))
        self.tabs.addTab(risk_widget, L("风险探测", "Risk detector"))
        self.tabs.addTab(self.t_eco, L("生态探测", "Ecological detector"))
        self.tabs.addTab(self.t_log, L("运行日志", "Log"))
        root.addWidget(self.tabs, 1)

        self._on_source_changed()

    @staticmethod
    def _make_table(headers):
        t = QTableWidget(0, len(headers))
        if headers:
            t.setHorizontalHeaderLabels(headers)
        t.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        t.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        t.setAlternatingRowColors(True)
        t.verticalHeader().setVisible(False)
        t.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        t.horizontalHeader().setStretchLastSection(True)
        t.setStyleSheet("QTableWidget::item{padding:4px 8px;}"
                        "QHeaderView::section{padding:5px 8px;background:#eff3f6;"
                        "border:none;border-bottom:1px solid #dbe1e8;font-weight:600;}")
        return t

    # ---------------- 数据源 ----------------

    def _on_source_changed(self):
        use_layer = self.rb_layer.isChecked()
        for w in (self.layer_combo, self.btn_refresh, self.chk_selected):
            w.setEnabled(use_layer)
        for w in (self.csv_edit, self.btn_browse):
            w.setEnabled(not use_layer)
        if use_layer:
            self._on_layer_changed()
        elif self.csv_edit.text().strip():
            self._load_csv()

    def _refresh_layers(self):
        self.layer_combo.blockSignals(True)
        self.layer_combo.clear()
        count = 0
        for lid, layer in QgsProject.instance().mapLayers().items():
            if layer.type() != QgsMapLayer.LayerType.VectorLayer:
                continue
            if layer.geometryType() not in (QgsWkbTypes.GeometryType.PointGeometry,
                                            QgsWkbTypes.GeometryType.LineGeometry,
                                            QgsWkbTypes.GeometryType.PolygonGeometry,
                                            QgsWkbTypes.GeometryType.NullGeometry,
                                            QgsWkbTypes.GeometryType.UnknownGeometry):
                continue
            self.layer_combo.addItem(layer.name(), lid)
            count += 1
        self.layer_combo.blockSignals(False)
        if count == 0:
            self.layer_combo.addItem(L("（当前工程没有矢量图层）",
                                       "(no vector layer in the project)"), None)
        self._on_layer_changed()

    def _current_layer(self):
        lid = self.layer_combo.currentData()
        return QgsProject.instance().mapLayer(lid) if lid else None

    def _on_layer_changed(self):
        if not self.rb_layer.isChecked():
            return
        layer = self._current_layer()
        self.y_combo.clear()
        self.x_list.clear()
        self._all_fields = []
        self._numeric_fields = []
        if layer is None:
            return

        fields = layer.fields()
        n_feat = layer.featureCount()
        skipped = []
        numeric_names = []
        all_names = []
        for idx in range(fields.count()):
            f = fields.at(idx)
            name = f.name()
            if self._is_id_field(layer, idx, f, n_feat):
                skipped.append(name)
                continue
            all_names.append(name)
            flag = _is_numeric_field(f)
            if flag is None:  # 文本字段，抽查前若干值判断是否存的是数字
                flag = self._looks_numeric(layer, name)
            if flag:
                numeric_names.append(name)

        self._set_fields(all_names, numeric_names)
        msg = L("已载入图层「%s」：%d 个字段，其中 %d 个数值字段",
                "Loaded layer %s: %d fields, %d numeric") % (
            layer.name(), len(all_names), len(numeric_names))
        if skipped:
            msg += L("（已自动忽略标识字段：%s）",
                     " (identifier fields ignored: %s)") % L("、", ", ").join(skipped)
        self.status.setText(msg)

    @staticmethod
    def _is_id_field(layer, idx, field, n_feat):
        """标识字段（fid / 每行唯一的文本列）不适合当因子：把每行单独分层会让 q 恒等于 1。"""
        name = field.name()
        if name.lower() in ("fid", "ogc_fid", "objectid", "gid"):
            return True
        flag = _is_numeric_field(field)
        if flag is True:
            return False
        if n_feat < 20:
            return False
        try:
            uniq = layer.uniqueValues(idx, n_feat)
            return len(uniq) >= n_feat
        except Exception:
            return False

    def _set_fields(self, all_names, numeric_names):
        self._all_fields = list(all_names)
        self._numeric_fields = list(numeric_names) if numeric_names else list(all_names)

        prev_y = self.y_combo.currentText()
        self.y_combo.blockSignals(True)
        self.y_combo.clear()
        for name in self._numeric_fields:
            self.y_combo.addItem(name)
        if prev_y in self._numeric_fields:
            self.y_combo.setCurrentText(prev_y)
        self.y_combo.blockSignals(False)
        self._rebuild_x()

    def _rebuild_x(self):
        """重建因子列表：排除因变量本身，并尽量保留用户已选的项。"""
        if not getattr(self, "_all_fields", None):
            self.x_list.clear()
            return
        y_name = self.y_combo.currentText()
        prev = {it.text() for it in self.x_list.selectedItems()}
        self.x_list.clear()
        for name in self._all_fields:
            if name == y_name:
                continue
            item = QListWidgetItem(name, self.x_list)
            if name in prev:
                item.setSelected(True)

    @staticmethod
    def _looks_numeric(layer, field_name, probe=12):
        n = 0
        for f in layer.getFeatures():
            v = f[field_name]
            if v is None:
                continue
            if to_float(v) is None:
                return False
            n += 1
            if n >= probe:
                break
        return n > 0

    def _browse_csv(self):
        path, _ = QFileDialog.getOpenFileName(
            self, L("选择数据文件", "Select a data file"), "",
            L("表格文件 (*.csv *.tsv *.txt);;所有文件 (*.*)",
              "Table files (*.csv *.tsv *.txt);;All files (*.*)"))
        if path:
            self.csv_edit.setText(path)
            self._load_csv()

    def _load_csv(self):
        path = self.csv_edit.text().strip()
        try:
            header, rows = read_csv_file(path)
        except Exception as e:
            QMessageBox.warning(self, L("读取失败", "Read failed"), str(e))
            return
        self._csv_cache = (header, rows)

        n = len(rows)
        keep, numeric = [], []
        probe = rows[:60]
        for name in header:
            if name.lower() in ("fid", "ogc_fid", "objectid", "gid"):
                continue
            vals = [r.get(name) for r in probe]
            if vals and all(to_float(v) is not None for v in vals):
                keep.append(name)
                numeric.append(name)
                continue
            if n >= 20 and len({str(r.get(name)) for r in rows}) >= n:
                continue  # 每行取值都不同 → 标识列，不适合当因子
            keep.append(name)

        self._set_fields(keep, numeric)
        self.status.setText(L("已载入 %s：%d 行、%d 列（可用变量 %d 个）",
                              "Loaded %s: %d rows, %d columns (%d usable variables)")
                            % (os.path.basename(path), n, len(header), len(keep)))

    # ---------------- 运行 ----------------

    def _collect_raw(self, names):
        """按列名取出原始值列表。"""
        if self.rb_layer.isChecked():
            layer = self._current_layer()
            if layer is None:
                raise ValueError(L("请先选择一个矢量图层", "Select a vector layer first"))
            use_sel = self.chk_selected.isChecked() and layer.selectedFeatureCount() > 0
            feats = layer.selectedFeatures() if use_sel else layer.getFeatures()
            cols = {n: [] for n in names}
            for f in feats:
                for n in names:
                    cols[n].append(f[n])
            kind = L("选中要素", "selected features") if use_sel else L("全部要素", "all features")
            self._source_desc = L("%s（%s）", "%s (%s)") % (layer.name(), kind)
            return cols
        if not self._csv_cache:
            self._load_csv()
        if not self._csv_cache:
            raise ValueError(L("请先选择一个 CSV 文件", "Select a CSV file first"))
        header, rows = self._csv_cache
        cols = {n: [] for n in names}
        for r in rows:
            for n in names:
                cols[n].append(r.get(n))
        self._source_desc = os.path.basename(self.csv_edit.text().strip())
        return cols

    def _prepare(self):
        y_name = self.y_combo.currentText().strip()
        if not y_name:
            raise ValueError(L("请选择因变量 Y", "Select the dependent variable Y"))
        x_items = self.x_list.selectedItems()
        x_names = [it.text() for it in x_items]
        if not x_names:
            raise ValueError(L("请至少选择一个解释因子 X",
                               "Select at least one explanatory factor X"))
        if y_name in x_names:
            raise ValueError(L("因变量 Y 不能同时作为解释因子",
                               "The dependent variable cannot also be a factor"))
        if len(x_names) > 10:
            raise ValueError(L("解释因子最多 10 个（交互探测是两两组合）",
                               "At most 10 factors (interaction detection is pairwise)"))

        names = [y_name] + x_names
        cols = self._collect_raw(names)
        total = len(cols[y_name])
        if total == 0:
            raise ValueError(L("数据为空", "The data is empty"))

        # 逐列判断类型
        kinds = {}
        for n in x_names:
            vals = cols[n]
            floats = [to_float(v) for v in vals]
            kinds[n] = "numeric" if all(v is not None for v in floats) else "categorical"

        # 联合剔除缺失
        keep = []
        for i in range(total):
            yv = to_float(cols[y_name][i])
            if yv is None:
                continue
            ok = True
            for n in x_names:
                v = cols[n][i]
                if kinds[n] == "numeric":
                    if to_float(v) is None:
                        ok = False
                        break
                elif v is None or str(v).strip() == "":
                    ok = False
                    break
            if ok:
                keep.append(i)
        if len(keep) < 20:
            raise ValueError(L("有效样本仅 %d 条（原始 %d 行），地理探测器建议至少 30 条",
                               "Only %d valid records left (%d rows); geodetector "
                               "needs at least 30") % (len(keep), total))

        y = [to_float(cols[y_name][i]) for i in keep]
        specs = []
        for n in x_names:
            if kinds[n] == "numeric":
                specs.append({"name": n, "values": [to_float(cols[n][i]) for i in keep], "kind": "numeric"})
            else:
                specs.append({"name": n, "values": [str(cols[n][i]) for i in keep], "kind": "categorical"})
        dropped = total - len(keep)
        return y, specs, dropped

    def _on_run(self):
        try:
            y, specs, dropped = self._prepare()
        except Exception as e:
            QMessageBox.warning(self, L("无法开始分析", "Cannot start the analysis"), str(e))
            return

        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            res = core.run(
                y, specs,
                method=self.method_combo.currentData(),
                bins=int(self.bins_spin.value()),
                p_method=self.p_combo.currentData(),
                auto_bins=self.chk_auto.isChecked(),
            )
        except Exception as e:
            QApplication.restoreOverrideCursor()
            self._log(L("运行失败：\n", "Run failed:\n") + traceback.format_exc())
            QMessageBox.critical(self, L("分析失败", "Analysis failed"), str(e))
            return
        QApplication.restoreOverrideCursor()

        self._result = res
        self._fill_tables(res)
        self._log(L("样本量 %d，剔除缺失 %d 条；因子 %d 个，交互 %d 组；数据源 %s",
                    "N = %d, %d records dropped; %d factors, %d interaction pairs; source: %s")
                  % (res["meta"]["n"], dropped, len(res["factors"]),
                     len(res["interaction"]), self._source_desc))

        s = core.summarize(res)
        self.status.setText(L("完成：主导因子 %s（q=%.4f），显著因子 %d/%d，增强型交互 %d 组",
                              "Done: dominant factor %s (q=%.4f), significant %d/%d, "
                              "enhanced interactions %d")
                            % (s["top"]["name"], s["top"]["q"], s["significant"],
                               s["n_factors"], s["enhance"]))
        self.btn_export.setEnabled(True)
        self.tabs.setCurrentIndex(0)

    # ---------------- 结果填充 ----------------

    def _fill_tables(self, res):
        fs = sorted(res["factors"], key=lambda d: -d["q"])
        t = self.t_factor
        t.setSortingEnabled(False)
        t.setRowCount(len(fs))
        for i, f in enumerate(fs):
            p = f["p"]
            star = "***" if p < 0.001 else ("**" if p < 0.01 else ("*" if p < 0.05 else "n.s."))
            f_val = float("inf") if f["F"] is None else float(f["F"])
            method = method_desc(f["method"])
            cols = [
                (f["name"], f["name"]),
                ("%.4f" % f["q"], f["q"]),
                ("< 0.001" if p < 0.001 else "%.4f" % p, p),
                ("∞" if f["F"] is None else "%.3f" % f["F"], f_val),
                (str(f["n_strata"]), f["n_strata"]),
                (method, None),
                (star, None),
            ]
            for j, (text, num) in enumerate(cols):
                item = QTableWidgetItem(text) if num is None else NumericItem(text, num)
                if j in (1, 2, 3, 4):
                    item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                if j == 0 and f["p"] < 0.05:
                    item.setToolTip(L("p = %.3g，显著", "p = %.3g, significant") % f["p"])
                t.setItem(i, j, item)
        t.setSortingEnabled(True)
        t.sortItems(1, Qt.SortOrder.DescendingOrder)   # 默认按 q 值从大到小

        t = self.t_inter
        t.setSortingEnabled(False)
        t.setRowCount(len(res["interaction"]))
        for i, d in enumerate(res["interaction"]):
            type_text = d.get("type_en", d["type"]) if is_english() else d["type"]
            cols = [
                ("%s ∩ %s" % (d["A"], d["B"]), None),
                ("%.4f" % d["q_a"], d["q_a"]),
                ("%.4f" % d["q_b"], d["q_b"]),
                ("%.4f" % d["q_ab"], d["q_ab"]),
                (type_text, None),
            ]
            for j, (text, num) in enumerate(cols):
                item = QTableWidgetItem(text) if num is None else NumericItem(text, num)
                if j in (1, 2, 3):
                    item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                t.setItem(i, j, item)
        t.setSortingEnabled(True)
        t.sortItems(3, Qt.SortOrder.DescendingOrder)   # 默认按叠加后 q 值排序

        # 风险探测：因子选择器
        self.risk_combo.blockSignals(True)
        self.risk_combo.clear()
        for f in fs:
            self.risk_combo.addItem(f["name"])
        self.risk_combo.blockSignals(False)
        self._fill_risk()

        # 生态探测矩阵
        names = [r["name"] for r in res["ecological"]["sig"]]
        t = self.t_eco
        t.clear()
        t.setColumnCount(len(names) + 1)
        t.setHorizontalHeaderLabels([""] + names)
        t.setRowCount(len(names))
        for i, row in enumerate(res["ecological"]["sig"]):
            t.setItem(i, 0, QTableWidgetItem(row["name"]))
            for j, v in enumerate(row["sig"]):
                item = QTableWidgetItem(v)
                item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                t.setItem(i, j + 1, item)

    def _fill_risk(self):
        if not self._result:
            return
        name = self.risk_combo.currentText()
        f = next((x for x in self._result["factors"] if x["name"] == name), None)
        if f is None:
            return

        t = self.t_risk
        t.setRowCount(len(f["strata"]))
        for i, s in enumerate(f["strata"]):
            vals = [str(s["layer"]), str(s["n"]), "%.4f" % s["mean"],
                    "%.4f" % s["sd"], "%.4f" % s["min"], "%.4f" % s["max"]]
            for j, v in enumerate(vals):
                item = QTableWidgetItem(v)
                if j > 0:
                    item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                t.setItem(i, j, item)

        rk = self._result["risk"][name]
        m = self.t_risk_sig
        m.clear()
        m.setColumnCount(len(rk["layers"]) + 1)
        m.setHorizontalHeaderLabels([""] + [str(x) for x in rk["layers"]])
        m.setRowCount(len(rk["layers"]))
        for i, layer_name in enumerate(rk["layers"]):
            m.setItem(i, 0, QTableWidgetItem(str(layer_name)))
            for j, v in enumerate(rk["sig"][i]):
                item = QTableWidgetItem(v)
                item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                m.setItem(i, j + 1, item)

    def _log(self, text):
        self.t_log.append(text)

    # ---------------- 导出 ----------------

    def _on_export(self):
        if not self._result:
            QMessageBox.information(self, L("提示", "Notice"),
                                    L("请先运行分析", "Run the analysis first"))
            return
        default_name = L("地理探测器报告.html", "geodetector_report.html")
        default = os.path.join(tempfile.gettempdir(), default_name)
        path, _ = QFileDialog.getSaveFileName(
            self, L("保存 HTML 报告", "Save HTML report"), default,
            L("HTML 文件 (*.html)", "HTML files (*.html)"))
        if not path:
            return
        title = L("地理探测器分析报告", "Geodetector analysis report")
        try:
            html_str = report.build_html(self._result, title=title, source=self._source_desc)
            with io.open(path, "w", encoding="utf-8") as f:
                f.write(html_str)
        except Exception:
            QMessageBox.critical(self, L("导出失败", "Export failed"), traceback.format_exc())
            return
        QDesktopServices.openUrl(QUrl.fromLocalFile(path))
        self._log(L("报告已保存：%s", "Report saved: %s") % path)
