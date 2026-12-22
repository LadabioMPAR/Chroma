"""Etapa 2: bancada de picos.

À esquerda, os padrões e as amostras do projeto; no centro, o cromatograma
escolhido com o ajuste e o resíduo; à direita, as opções de ajuste, a tabela
de picos e o pico selecionado comparado nos quatro modelos.

As opções valem para o projeto inteiro: ao mudar uma, o arquivo aberto é
reajustado na hora e os demais em segundo plano, para a coluna de R² da lista
mostrar logo onde o ajuste ficou ruim.
"""

from PySide6.QtCore import QObject, QRect, QRunnable, QSize, Qt, QThreadPool, QTimer, Signal
from PySide6.QtGui import QBrush, QColor, QFont, QKeySequence, QPainter, QShortcut
from PySide6.QtWidgets import (
    QAbstractItemView, QComboBox, QDoubleSpinBox, QGridLayout, QHBoxLayout, QHeaderView,
    QListWidget, QListWidgetItem, QPushButton, QSpinBox, QStyle, QStyledItemDelegate,
    QTableWidgetItem, QVBoxLayout, QWidget,
)

from chroma.app import theme
from chroma.app.plot import ChromatogramPlot
from chroma.app.project import MODEL_INFO, model_names
from chroma.app.widgets import (
    LEFT, RIGHT, Hint, Segmented, box_pixmap, chip, clear_layout, dot_icon, fit_table_height,
    label, line_pixmap, panel, set_role, side_scroll, table,
)
from chroma.models import get_model

ROLE_CHROM = Qt.ItemDataRole.UserRole + 1
ROLE_HEADER = Qt.ItemDataRole.UserRole + 2
R2_WARN = 0.99


class FileDelegate(QStyledItemDelegate):
    """Linha da lista de arquivos: bolinhas dos analitos, nome, concentrações
    (padrões) e o pior R² dos picos atribuídos."""

    def __init__(self, bancada):
        super().__init__()
        self.b = bancada

    def sizeHint(self, option, index):
        if index.data(ROLE_HEADER):
            return QSize(option.rect.width(), 34)
        if index.data(ROLE_CHROM) is None:
            return index.data(Qt.ItemDataRole.SizeHintRole) or QSize(option.rect.width(), 56)
        return QSize(option.rect.width(), 46)

    def paint(self, p, option, index):
        p.save()
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = option.rect
        header = index.data(ROLE_HEADER)
        if header:
            f = QFont(option.font)
            f.setBold(True)
            f.setPointSizeF(f.pointSizeF() * 1.05)
            p.setFont(f)
            p.setPen(QColor(theme.TEXT))
            p.drawText(r.adjusted(8, 8, -8, 0), LEFT, header)
            p.restore()
            return
        chrom = index.data(ROLE_CHROM)
        if chrom is None:          # linha com um aviso (sem padrões, sem amostras)
            p.restore()
            return
        proj = self.b.project
        selected = option.state & QStyle.StateFlag.State_Selected
        hover = option.state & QStyle.StateFlag.State_MouseOver
        box = r.adjusted(2, 1, -2, -1)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(theme.INK) if selected else QColor("#E9EDF0") if hover
                   else Qt.BrushStyle.NoBrush)
        p.drawRoundedRect(box, 6, 6)
        if option.state & QStyle.StateFlag.State_HasFocus and not selected:
            p.setPen(QColor(theme.INK))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRoundedRect(box, 6, 6)

        x = box.left() + 10
        cy = box.center().y()
        cols = [proj.analyte(a).color for a in chrom.concentrations if proj.analyte(a)] \
            or [theme.NEUTRAL_PEAK]
        for i, c in enumerate(cols[:3]):
            p.setBrush(QColor(c))
            p.setPen(QColor("#FFFFFF") if selected else Qt.PenStyle.NoPen)
            p.drawEllipse(x + i * 6, cy - 5, 10, 10)
        x += 22 + 6 * (min(len(cols), 3) - 1)

        main = QColor("#FFFFFF") if selected else QColor(theme.TEXT)
        sub = QColor("#C9D3E3") if selected else QColor(theme.MUTED)
        res = proj.cached(chrom)
        r2txt = theme.r2(res.min_r2()) if res is not None else "…"
        fm = p.fontMetrics()
        r2w = fm.horizontalAdvance("0,0000") + 4
        name = chrom.stem + ("  ✎" if chrom.has_edits else "")
        text_rect = QRect(x, box.top() + 5, box.right() - x - r2w - 10, box.height() // 2 - 3)
        p.setPen(main)
        p.drawText(text_rect, LEFT, fm.elidedText(name, Qt.TextElideMode.ElideMiddle,
                                                  text_rect.width()))
        subtxt = ", ".join(f"{a} {theme.num(c)}" for a, c in chrom.concentrations.items()) \
            if chrom.concentrations else "amostra"
        sub_rect = text_rect.translated(0, box.height() // 2 - 3)
        p.setPen(sub)
        p.drawText(sub_rect, LEFT, fm.elidedText(subtxt, Qt.TextElideMode.ElideRight,
                                                 sub_rect.width()))
        warn = res is not None and res.min_r2() < R2_WARN
        p.setPen(QColor("#FFD7A8") if (warn and selected) else QColor(theme.WARN) if warn else sub)
        p.drawText(QRect(box.right() - r2w - 8, box.top(), r2w, box.height()), RIGHT, r2txt)
        p.restore()


# ---------------------------------------------------------------- ajuste em 2º plano
class _FitSignals(QObject):
    progress = Signal(int, int, int)      # geração, feitos, total
    finished = Signal(int)


class _FitAll(QRunnable):
    def __init__(self, project, jobs, settings, generation):
        super().__init__()
        self.project, self.jobs, self.settings, self.gen = project, jobs, settings, generation
        self.signals = _FitSignals()
        self.cancelled = False

    def run(self):
        try:
            for n, (chrom, idx) in enumerate(self.jobs, 1):
                if self.cancelled:
                    return
                self.project.fit_indices(chrom, self.settings, idx)
                self.signals.progress.emit(self.gen, n, len(self.jobs))
            self.signals.finished.emit(self.gen)
        except RuntimeError:      # a tela foi fechada no meio do ajuste
            pass


# ---------------------------------------------------------------- a tela
class Bancada(QWidget):
    changed = Signal()            # o projeto mudou (cabeçalho e outras etapas)

    def __init__(self, project, parent=None):
        super().__init__(parent)
        self.project = project
        self.current = None           # Chromatogram aberto
        self.selected = None          # peak_index selecionado
        self.view_mode = "regiao"
        self._gen = 0
        self._job = None
        self._refit_timer = QTimer(self, singleShot=True, interval=350)
        self._refit_timer.timeout.connect(self.fit_all_background)

        root = QHBoxLayout(self)
        root.setContentsMargins(14, 0, 14, 14)
        root.setSpacing(12)
        root.addWidget(self._build_list(), 0)
        root.addWidget(self._build_center(), 1)
        root.addWidget(self._build_side(), 0)

        QShortcut(QKeySequence.StandardKey.Delete, self, activated=self._remove_selected)
        self.reload()

    # ------------------------------------------------------------ montagem
    def _build_list(self):
        f, lay = panel((6, 4, 6, 8))
        f.setFixedWidth(260)
        self.files = QListWidget()
        self.files.setItemDelegate(FileDelegate(self))
        self.files.setMouseTracking(True)
        self.files.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.files.setAccessibleName("Cromatogramas do projeto")
        self.files.currentItemChanged.connect(self._on_file_changed)
        lay.addWidget(self.files)
        return f

    def _build_center(self):
        f, lay = panel()
        lay.setSpacing(6)
        top = QHBoxLayout()
        titles = QVBoxLayout()
        titles.setSpacing(0)
        self.title = label("", "h2")
        self.subtitle = label("", muted=True)
        titles.addWidget(self.title)
        titles.addWidget(self.subtitle)
        top.addLayout(titles, 1)
        self.view_seg = Segmented([("regiao", "Região dos analitos"), ("toda", "Corrida inteira")],
                                  "Vista")
        self.view_seg.changed.connect(self._set_view)
        top.addWidget(self.view_seg, 0, Qt.AlignmentFlag.AlignTop)
        lay.addLayout(top)

        self.legend = QHBoxLayout()
        self.legend.setSpacing(16)
        lay.addLayout(self.legend)
        lay.addWidget(label("Clique no traço para marcar um pico. Clique num marcador para "
                            "selecioná-lo; clique direito ou Delete o retira.", muted=True))

        self.plot = ChromatogramPlot()
        self.plot.setMinimumHeight(420)
        self.plot.peakClicked.connect(self._select_peak)
        self.plot.addPeakAt.connect(self._add_peak)
        self.plot.removePeak.connect(self._remove_peak)
        lay.addWidget(self.plot, 1)
        return f

    def _build_side(self):
        side = QWidget()
        col = QVBoxLayout(side)
        col.setContentsMargins(0, 0, 4, 0)
        col.setSpacing(12)

        # --- Ajuste
        f, lay = panel()
        lay.addWidget(label("Ajuste", "h2"))
        lay.addWidget(label("Modelo do pico", muted=True))
        self.model_seg = Segmented([(m, m) for m in model_names()], "Modelo do pico")
        self.model_seg.changed.connect(lambda m: self._set_setting(model=m))
        lay.addWidget(self.model_seg)
        self.model_desc = label("", muted=True, wrap=True)
        lay.addWidget(self.model_desc)

        grid = QGridLayout()
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(2)
        self.det_label = label("Proeminência", muted=True)
        self.det_value = QDoubleSpinBox(decimals=3, minimum=0.0, maximum=1e6, singleStep=0.01)
        self.det_value.setAccessibleName("Limiar de detecção")
        self.dist_value = QSpinBox(minimum=1, maximum=10000)
        self.dist_value.setAccessibleName("Distância mínima entre picos, em pontos")
        self.win_value = QSpinBox(minimum=1, maximum=100000)
        self.win_value.setAccessibleName("Janela de ajuste, em pontos para cada lado")
        for w in (self.det_value, self.dist_value, self.win_value):
            w.setButtonSymbols(QSpinBox.ButtonSymbols.NoButtons)
            w.setAlignment(Qt.AlignmentFlag.AlignRight)
            w.setKeyboardTracking(False)
        for c, (lbl, w) in enumerate([(self.det_label, self.det_value),
                                      (label("Distância (pts)", muted=True), self.dist_value),
                                      (label("Janela (± pts)", muted=True), self.win_value)]):
            grid.addWidget(lbl, 0, c)
            grid.addWidget(w, 1, c)
        lay.addLayout(grid)
        self.det_value.valueChanged.connect(self._on_detect_changed)
        self.dist_value.valueChanged.connect(lambda v: self._set_setting(distance=int(v)))
        self.win_value.valueChanged.connect(lambda v: self._set_setting(extra_window=int(v)))

        row = QHBoxLayout()
        row.addWidget(label("Picos sobrepostos", muted=True))
        row.addStretch(1)
        self.mode_seg = Segmented([("individual", "Um a um"), ("cluster", "Juntos")],
                                  "Picos sobrepostos")
        self.mode_seg.changed.connect(lambda m: self._set_setting(mode=m))
        self.mode_seg.setToolTip("Um a um: cada pico na sua janela.\n"
                                 "Juntos: picos que se encostam são ajustados como soma, "
                                 "com uma reta de linha de base local.")
        row.addWidget(self.mode_seg)
        lay.addLayout(row)
        self.status = label("", muted=True, wrap=True)
        lay.addWidget(self.status)
        col.addWidget(f)

        # --- Picos detectados
        f, lay = panel()
        head = QHBoxLayout()
        head.addWidget(label("Picos detectados", "h2"))
        head.addStretch(1)
        self.n_peaks = label("", muted=True)
        head.addWidget(self.n_peaks)
        lay.addLayout(head)
        self.table = table(["Tempo (min)", "Área", "R²", "Analito"], stretch=3)
        self.table.itemSelectionChanged.connect(self._on_table_selection)
        lay.addWidget(self.table)
        self.reset_btn = QPushButton("Desfazer as correções deste arquivo")
        self.reset_btn.setToolTip("Volta aos picos detectados e à atribuição automática")
        self.reset_btn.clicked.connect(self._reset_peaks)
        lay.addWidget(self.reset_btn)
        col.addWidget(f)

        # --- Pico selecionado
        f, lay = panel()
        head = QHBoxLayout()
        self.sel_title = label("", "h2", wrap=True)
        head.addWidget(self.sel_title, 1)
        self.remove_btn = QPushButton("Retirar")
        self.remove_btn.setToolTip("Retirar este pico do ajuste (Delete)")
        self.remove_btn.clicked.connect(self._remove_selected)
        head.addWidget(self.remove_btn, 0, Qt.AlignmentFlag.AlignTop)
        lay.addLayout(head)
        arow = QHBoxLayout()
        arow.addWidget(label("Analito deste pico", muted=True))
        self.assign_box = QComboBox()
        self.assign_box.setAccessibleName("Analito deste pico")
        self.assign_box.activated.connect(self._on_assign)
        arow.addWidget(self.assign_box, 1)
        lay.addLayout(arow)
        self.assign_note = label("", muted=True, wrap=True)
        lay.addWidget(self.assign_note)
        self.params = QGridLayout()
        self.params.setHorizontalSpacing(18)
        self.params.setVerticalSpacing(2)
        lay.addLayout(self.params)
        lay.addSpacing(4)
        lay.addWidget(label("O mesmo pico nos quatro modelos", "h3"))
        self.cmp = table(["Modelo", "Área", "R²", "vs. atual"], selectable=False)
        self.cmp.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        lay.addWidget(self.cmp)
        self.cmp_note = label("", muted=True, wrap=True)
        lay.addWidget(self.cmp_note)
        self.sel_panel = f
        col.addWidget(f)
        col.addStretch(1)
        return side_scroll(side, 392)

    # ------------------------------------------------------------ recarregar
    def reload(self):
        """Refaz lista, legenda e faixas (depois de mudar analitos ou arquivos)."""
        self.plot.set_bands(self.project.analytes, self.project.tolerance)
        clear_layout(self.legend)
        self.legend.addWidget(Hint(line_pixmap(theme.INK), "Sinal"))
        self.legend.addWidget(Hint(line_pixmap(theme.FIT, True), "Soma do ajuste"))
        tol = theme.fmt(self.project.tolerance, 2)
        self.legend.addWidget(Hint(box_pixmap(theme.NEUTRAL_PEAK),
                                   f"Faixa de retenção ± {tol} min"))
        for an in sorted(self.project.analytes, key=lambda a: a.peak_time):
            self.legend.addWidget(chip(an.name, an.color))
        self.legend.addStretch(1)
        self._populate_list()
        self._sync_controls()
        chroms = self.project.chromatograms
        if self.current not in chroms:
            self.current = None
        target = self.current or next(iter(chroms), None)
        if target is not None:
            self.open_file(target, self.selected if target is self.current else None)
        else:
            self.title.setText("Nenhum cromatograma")
            self.subtitle.setText("Escolha a pasta dos cromatogramas na etapa Importar.")
            self.plot.clear()
            self.table.setRowCount(0)
            self.sel_panel.hide()
        self.fit_all_background()

    def _populate_list(self):
        self.files.blockSignals(True)
        self.files.clear()

        def header(text):
            it = QListWidgetItem()
            it.setData(ROLE_HEADER, text)
            it.setFlags(Qt.ItemFlag.NoItemFlags)
            self.files.addItem(it)

        def note(text):
            it = QListWidgetItem()
            it.setFlags(Qt.ItemFlag.NoItemFlags)
            it.setSizeHint(QSize(200, 84))
            self.files.addItem(it)
            w = label(text, muted=True, wrap=True)
            w.setContentsMargins(8, 0, 8, 0)
            self.files.setItemWidget(it, w)

        header("Padrões")
        if not self.project.standards:
            note("Nenhum padrão. Dê as concentrações dos padrões na etapa Importar.")
        for c in self.project.standards:
            it = QListWidgetItem(c.stem)
            it.setData(ROLE_CHROM, c)
            self.files.addItem(it)
        header("Amostras")
        if not self.project.samples:
            note("Nenhuma amostra fora dos padrões. A pasta de amostras é escolhida "
                 "na etapa Importar.")
        for c in self.project.samples:
            it = QListWidgetItem(c.stem)
            it.setData(ROLE_CHROM, c)
            self.files.addItem(it)
        self.files.blockSignals(False)

    def _item_of(self, chrom):
        for i in range(self.files.count()):
            if self.files.item(i).data(ROLE_CHROM) is chrom:
                return self.files.item(i)
        return None

    def _on_file_changed(self, item, _prev):
        c = item.data(ROLE_CHROM) if item else None
        if c is not None and c is not self.current:
            self.current = c
            self.selected = None
            self.refresh(reset_view=True)

    def open_file(self, chrom, peak_index=None):
        """Abre um cromatograma (também chamado pelas outras etapas)."""
        if chrom not in self.project.chromatograms:
            return
        self.current = chrom
        self.selected = peak_index
        it = self._item_of(chrom)
        if it:
            self.files.blockSignals(True)
            self.files.setCurrentItem(it)
            self.files.scrollToItem(it)
            self.files.blockSignals(False)
        self.refresh(reset_view=True)

    # ------------------------------------------------------------ opções
    def _sync_controls(self):
        s = self.project.settings
        for w in (self.det_value, self.dist_value, self.win_value):
            w.blockSignals(True)
        if s.method == "relative_height":
            self.det_label.setText("Altura relativa")
            self.det_value.setValue(s.height_rel)
        else:
            self.det_label.setText("Proeminência")
            self.det_value.setValue(s.prominence)
        self.dist_value.setValue(s.distance)
        self.win_value.setValue(s.extra_window)
        for w in (self.det_value, self.dist_value, self.win_value):
            w.blockSignals(False)
        self.model_seg.set_value(s.model)
        self.mode_seg.set_value(s.mode)
        self.view_seg.set_value(self.view_mode)
        self.model_desc.setText(MODEL_INFO.get(s.model, ""))

    def _on_detect_changed(self, v):
        if self.project.settings.method == "relative_height":
            self._set_setting(height_rel=float(v))
        else:
            self._set_setting(prominence=float(v))

    def _set_setting(self, **kw):
        new = self.project.settings.with_(**kw)
        if new == self.project.settings:
            return
        self.project.set_settings(new)
        self._sync_controls()
        self.refresh()
        self._refit_timer.start()
        self.changed.emit()

    def fit_all_background(self):
        if self._job is not None:
            self._job.cancelled = True
        self._gen += 1
        s = self.project.settings
        chroms = list(dict.fromkeys(self.project.chromatograms + self.project.quant_files))
        jobs = [(c, self.project.peak_indices(c, s)) for c in chroms]
        if not jobs:
            self.status.setText("")
            return
        job = _FitAll(self.project, jobs, s, self._gen)
        job.signals.progress.connect(self._on_fit_progress)
        job.signals.finished.connect(self._on_fit_finished)
        self._job = job
        self.status.setText(f"Ajustando os {len(jobs)} cromatogramas com {s.model}…")
        set_role(self.status, None)
        QThreadPool.globalInstance().start(job)

    def _on_fit_progress(self, gen, done, total):
        if gen == self._gen:
            self.files.viewport().update()

    def _on_fit_finished(self, gen):
        if gen != self._gen:
            return
        self._job = None
        chroms = self.project.chromatograms
        res = [self.project.cached(c) for c in chroms]
        bad = [c.stem for c, r in zip(chroms, res) if r is not None and r.min_r2() < R2_WARN]
        s = self.project.settings
        modo = "um a um" if s.mode == "individual" else "picos juntos"
        txt = f"{len(res)} cromatogramas ajustados com {s.model}, {modo}."
        if bad:
            txt += (f" R² abaixo de 0,99 em {len(bad)}: {', '.join(bad[:4])}"
                    + ("…" if len(bad) > 4 else "."))
        self.status.setText(txt)
        set_role(self.status, "warn" if bad else None)
        self.files.viewport().update()

    # ------------------------------------------------------------ vista
    def _set_view(self, mode):
        self.view_mode = mode
        self._apply_view()

    def _apply_view(self):
        if self.current is None:
            return
        t, _ = self.current.data()
        win = self.project.analyte_window()
        if self.view_mode == "regiao" and win:
            self.plot.set_xrange(max(win[0], float(t[0])), min(win[1], float(t[-1])))
        else:
            self.plot.set_xrange(float(t[0]), float(t[-1]))

    # ------------------------------------------------------------ desenho
    def _colors(self, result):
        out = []
        for a in result.analyte_of:
            an = self.project.analyte(a) if a else None
            out.append(an.color if an else theme.NEUTRAL_PEAK)
        return out

    def refresh(self, reset_view=False):
        c = self.current
        if c is None:
            return
        t, y = c.data()
        res = self.project.fit(c)
        if self.selected is not None and self.selected not in res.peak_indices:
            self.selected = None
        if self.selected is None:
            # abre no pico do analito do padrão, ou no primeiro pico com analito
            names = list(c.concentrations) + [a for a in res.analyte_of if a]
            for a in names:
                j = res.peak_of(a)
                if j is not None:
                    self.selected = res.peaks[j]["peak_index"]
                    break
        self.plot.show(t, y, res, self._colors(res), self.selected)
        if reset_view:
            self._apply_view()

        self.title.setText(c.stem)
        if c.concentrations:
            conc = ", ".join(f"{a} {theme.num(v)}" for a, v in c.concentrations.items())
            self.subtitle.setText(f"Padrão: {conc}. Modelo {res.settings.model}.")
        else:
            self.subtitle.setText(f"Amostra. Modelo {res.settings.model}.")
        self._fill_table(res)
        self._fill_selected(res)
        self.reset_btn.setVisible(c.has_edits)
        self.files.viewport().update()

    def _fill_table(self, res):
        self.table.blockSignals(True)
        self.table.setRowCount(len(res.peaks))
        sel_row = None
        c = self.current
        for r, (pr, an) in enumerate(zip(res.peaks, res.analyte_of)):
            tt = QTableWidgetItem(theme.fmt(pr["peak_time"], 2))
            if c.is_manual(pr["peak_index"]):
                f = tt.font()
                f.setItalic(True)
                tt.setFont(f)
                tt.setToolTip("Marcado à mão")
            area = QTableWidgetItem(theme.sig(pr["area"]))
            r2 = QTableWidgetItem(theme.r2(pr["R2"]))
            if not pr["success"]:
                r2.setText("falhou")
                r2.setForeground(QBrush(QColor(theme.WARN)))
                r2.setToolTip(pr.get("error", ""))
            elif pr["R2"] < R2_WARN:
                r2.setForeground(QBrush(QColor(theme.WARN)))
            for it in (tt, area, r2):
                it.setTextAlignment(RIGHT)
            a_obj = self.project.analyte(an) if an else None
            text = an or "sem analito"
            if an and an in c.overrides:
                text += " (à mão)"
            ai = QTableWidgetItem(text)
            ai.setIcon(dot_icon(a_obj.color if a_obj else theme.NEUTRAL_PEAK))
            if not an:
                ai.setForeground(QBrush(QColor(theme.MUTED)))
            for col, it in enumerate((tt, area, r2, ai)):
                self.table.setItem(r, col, it)
            if pr["peak_index"] == self.selected:
                sel_row = r
        self.table.clearSelection()
        if sel_row is not None:
            self.table.selectRow(sel_row)
        fit_table_height(self.table)
        self.table.blockSignals(False)
        n = len(res.peaks)
        na = sum(1 for a in res.analyte_of if a)
        self.n_peaks.setText(f"{n} {'pico' if n == 1 else 'picos'}, {na} com analito")

    def _fill_selected(self, res):
        clear_layout(self.params)
        j = next((k for k, p in enumerate(res.peaks) if p["peak_index"] == self.selected), None)
        self.sel_panel.setVisible(j is not None)
        if j is None:
            return
        pr, an = res.peaks[j], res.analyte_of[j]
        self.sel_title.setText(f"Pico em {theme.fmt(pr['peak_time'], 2)} min")

        self.assign_box.blockSignals(True)
        self.assign_box.clear()
        self.assign_box.addItem("sem analito", None)
        for a in self.project.analytes:
            self.assign_box.addItem(dot_icon(a.color), a.name, a.name)
        self.assign_box.setCurrentIndex(max(0, self.assign_box.findData(an)) if an else 0)
        self.assign_box.blockSignals(False)
        absent = [k for k, v in self.current.overrides.items() if v is None]
        notes = []
        if an and an in self.current.overrides:
            notes.append(f"{an} atribuído à mão a este pico.")
        elif an:
            notes.append(f"Atribuído por estar a até {theme.fmt(self.project.tolerance, 2)} min "
                         f"do tempo de retenção de {an}.")
        if absent:
            notes.append("Marcado como ausente neste arquivo: " + ", ".join(absent) + ".")
        self.assign_note.setText(" ".join(notes))
        self.assign_note.setVisible(bool(notes))

        names = get_model(res.settings.model).param_names
        for k, n in enumerate(names):
            r, c = divmod(k, 2)
            self.params.addWidget(label(theme.GREEK.get(n, n), muted=True), r * 2, c)
            self.params.addWidget(label(theme.sig(pr["params"].get(n))), r * 2 + 1, c)

        rows = self.project.compare_models(self.current, pr["peak_index"])
        cur = pr["area"]
        self.cmp.setRowCount(len(rows))
        for r, (m, area, r2) in enumerate(rows):
            diff = "atual" if m == res.settings.model else (
                "—" if not cur or area != area else theme.pct(area / cur - 1))
            items = [QTableWidgetItem(m), QTableWidgetItem(theme.sig(area)),
                     QTableWidgetItem(theme.r2(r2)), QTableWidgetItem(diff)]
            for i, it in enumerate(items):
                it.setTextAlignment(RIGHT if i else LEFT)
                if m == res.settings.model:
                    f = it.font()
                    f.setBold(True)
                    it.setFont(f)
                self.cmp.setItem(r, i, it)
        fit_table_height(self.cmp)
        best = max(rows, key=lambda x: -1 if x[2] != x[2] else x[2])
        self.cmp_note.setText(
            f"Maior R² com {best[0]}. Use o mesmo modelo nos padrões e nas amostras: "
            "a curva corrige a diferença de área entre modelos.")

    # ------------------------------------------------------------ picos
    def _select_peak(self, peak_index):
        self.selected = peak_index
        self.refresh()

    def _on_table_selection(self):
        rows = self.table.selectionModel().selectedRows()
        if not rows:
            return
        res = self.project.fit(self.current)
        i = res.peaks[rows[0].row()]["peak_index"]
        if i != self.selected:
            self._select_peak(i)

    def _edited(self):
        self.refresh()
        self.changed.emit()

    def _add_peak(self, time_min):
        self.selected = self.project.add_peak(self.current, time_min)
        self._edited()

    def _remove_peak(self, peak_index):
        self.project.remove_peak(self.current, peak_index)
        if self.selected == peak_index:
            self.selected = None
        self._edited()

    def _remove_selected(self):
        if self.selected is not None and self.current is not None:
            self._remove_peak(self.selected)

    def _reset_peaks(self):
        self.project.reset_peaks(self.current)
        self.selected = None
        self._edited()

    def _on_assign(self, _index):
        if self.selected is None:
            return
        self.project.assign(self.current, self.selected, self.assign_box.currentData())
        self._edited()

    def wait_fits(self, msecs=60000):
        """Espera o ajuste em segundo plano terminar (antes de curvas e quantificação)."""
        QThreadPool.globalInstance().waitForDone(msecs)
        from PySide6.QtCore import QCoreApplication
        QCoreApplication.processEvents()
