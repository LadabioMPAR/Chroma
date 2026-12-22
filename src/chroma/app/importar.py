"""Etapa 1: importar.

Onde estão os cromatogramas (e a conversão dos .cdf do HPLC para CSV), quais
são os analitos e qual a concentração de cada analito em cada padrão. Um
arquivo com alguma concentração é padrão; os demais da pasta de amostras são
amostras.
"""

import os

from PySide6.QtCore import QObject, QRunnable, Qt, QThreadPool, Signal
from PySide6.QtGui import QBrush, QColor
from PySide6.QtWidgets import (
    QAbstractItemView, QFileDialog, QGridLayout, QHBoxLayout, QHeaderView, QInputDialog,
    QMessageBox, QPushButton, QTableWidgetItem, QVBoxLayout, QWidget,
)

from chroma.app import theme
from chroma.app.widgets import (
    LEFT, RIGHT, dot_icon, elided, fit_table_height, label, left_first_header, panel,
    parse_number, set_role, side_scroll, table,
)


class _ConvertSignals(QObject):
    progress = Signal(int, int, str)
    done = Signal(object)


class _Convert(QRunnable):
    def __init__(self, project, raw_dir):
        super().__init__()
        self.project, self.raw_dir = project, raw_dir
        self.signals = _ConvertSignals()

    def run(self):
        try:
            out = self.project.import_cdf(
                self.raw_dir, on_progress=lambda i, n, nome: self.signals.progress.emit(i, n, nome))
        except Exception as exc:      # mostra o erro na tela em vez de derrubar a janela
            out = exc
        self.signals.done.emit(out)


class Importar(QWidget):
    changed = Signal()          # algo mudou no projeto
    structure = Signal()        # mudaram arquivos ou analitos (a bancada recarrega)

    def __init__(self, project, parent=None):
        super().__init__(parent)
        self.project = project
        self._job = None
        root = QHBoxLayout(self)
        root.setContentsMargins(14, 0, 14, 14)
        root.setSpacing(12)
        root.addWidget(self._build_left(), 0)
        root.addWidget(self._build_grid(), 1)

    # ------------------------------------------------------------ montagem
    def _build_left(self):
        side = QWidget()
        col = QVBoxLayout(side)
        col.setContentsMargins(0, 0, 4, 0)
        col.setSpacing(12)

        f, lay = panel()
        lay.addWidget(label("Pastas", "h2"))
        g = QGridLayout()
        g.setHorizontalSpacing(8)
        g.setVerticalSpacing(4)
        g.addWidget(label("Cromatogramas (CSV) dos padrões", muted=True), 0, 0, 1, 2)
        self.chrom_path = label("")
        g.addWidget(self.chrom_path, 1, 0)
        b = QPushButton("Escolher…")
        b.clicked.connect(self._pick_chrom)
        g.addWidget(b, 1, 1, Qt.AlignmentFlag.AlignTop)
        g.addWidget(label("Amostras a quantificar", muted=True), 2, 0, 1, 2)
        self.sample_path = label("")
        g.addWidget(self.sample_path, 3, 0)
        b = QPushButton("Escolher…")
        b.clicked.connect(self._pick_samples)
        g.addWidget(b, 3, 1, Qt.AlignmentFlag.AlignTop)
        g.setColumnStretch(0, 1)
        lay.addLayout(g)
        self.same_btn = QPushButton("Amostras na mesma pasta dos padrões")
        self.same_btn.clicked.connect(self._same_folder)
        lay.addWidget(self.same_btn)
        self.count = label("", muted=True, wrap=True)
        lay.addWidget(self.count)
        col.addWidget(f)

        f, lay = panel()
        lay.addWidget(label("Arquivos do HPLC", "h2"))
        lay.addWidget(label("Converte os .cdf exportados pelo equipamento em CSVs (tempo, sinal) "
                            "na pasta dos cromatogramas. Nenhum arquivo é sobrescrito.",
                            muted=True, wrap=True))
        self.cdf_btn = QPushButton("Converter pasta de .cdf…")
        self.cdf_btn.clicked.connect(self._convert)
        lay.addWidget(self.cdf_btn)
        self.cdf_status = label("", muted=True, wrap=True)
        lay.addWidget(self.cdf_status)
        col.addWidget(f)

        f, lay = panel()
        head = QHBoxLayout()
        head.addWidget(label("Analitos", "h2"))
        head.addStretch(1)
        add = QPushButton("Adicionar")
        add.clicked.connect(self._add_analyte)
        head.addWidget(add)
        self.rm_btn = QPushButton("Remover")
        self.rm_btn.clicked.connect(self._remove_analyte)
        head.addWidget(self.rm_btn)
        lay.addLayout(head)
        self.an_table = table(["Nome", "Tempo de retenção (min)"], stretch=0)
        self.an_table.setEditTriggers(QAbstractItemView.EditTrigger.DoubleClicked
                                      | QAbstractItemView.EditTrigger.EditKeyPressed
                                      | QAbstractItemView.EditTrigger.SelectedClicked)
        self.an_table.itemChanged.connect(self._on_analyte_edit)
        lay.addWidget(self.an_table)
        lay.addWidget(label("Dois cliques para editar. O tempo de retenção decide qual pico é de "
                            "qual analito, com a tolerância da etapa Curvas.",
                            muted=True, wrap=True))
        self.an_msg = label("", wrap=True)
        self.an_msg.hide()
        lay.addWidget(self.an_msg)
        col.addWidget(f)
        col.addStretch(1)
        return side_scroll(side, 420)

    def _build_grid(self):
        f, lay = panel()
        lay.addWidget(label("Padrões e concentrações", "h2"))
        lay.addWidget(label("Escreva a concentração de cada analito em cada padrão. Deixe vazio "
                            "o que não é padrão daquele analito; um arquivo sem nenhuma "
                            "concentração é amostra.", muted=True, wrap=True))
        self.grid = table(["Arquivo"], selectable=False)
        self.grid.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.grid.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectItems)
        self.grid.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.grid.setEditTriggers(QAbstractItemView.EditTrigger.AllEditTriggers)
        self.grid.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.grid.itemChanged.connect(self._on_conc_edit)
        lay.addWidget(self.grid, 1)
        self.grid_msg = label("", wrap=True)
        self.grid_msg.hide()
        lay.addWidget(self.grid_msg)
        return f

    # ------------------------------------------------------------ dados
    def refresh(self):
        p = self.project
        elided(self.chrom_path, p.chrom_dir, 270)
        elided(self.sample_path, p.sample_dir, 270)
        same = os.path.normcase(p.chrom_dir) == os.path.normcase(p.sample_dir)
        self.same_btn.setVisible(not same)
        ns, na = len(p.standards), len(p.samples)
        missing = "" if os.path.isdir(p.chrom_dir) else " A pasta dos cromatogramas não existe."
        self.count.setText(f"{len(p.files)} CSVs na pasta dos padrões: {ns} padrões. "
                           f"{na} amostras fora dos padrões.{missing}")

        self.an_table.blockSignals(True)
        self.an_table.setRowCount(len(p.analytes))
        for r, a in enumerate(p.analytes):
            n = QTableWidgetItem(a.name)
            n.setIcon(dot_icon(a.color))
            n.setData(Qt.ItemDataRole.UserRole, a.name)
            n.setTextAlignment(LEFT)
            t = QTableWidgetItem(theme.num(a.peak_time))
            t.setData(Qt.ItemDataRole.UserRole, a.name)
            t.setTextAlignment(RIGHT)
            for it in (n, t):
                it.setFlags(it.flags() | Qt.ItemFlag.ItemIsEditable)
            self.an_table.setItem(r, 0, n)
            self.an_table.setItem(r, 1, t)
        fit_table_height(self.an_table)
        self.an_table.blockSignals(False)
        self.rm_btn.setEnabled(bool(p.analytes))

        heads = ["Arquivo"] + [a.name for a in p.analytes]
        self.grid.blockSignals(True)
        self.grid.clear()
        self.grid.setColumnCount(len(heads))
        self.grid.setHorizontalHeaderLabels(heads)
        left_first_header(self.grid)
        hh = self.grid.horizontalHeader()
        hh.setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        hh.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        files = sorted(p.files, key=lambda c: (not c.is_standard, c.name.lower()))
        self._grid_files = files
        self.grid.setRowCount(len(files))
        for r, c in enumerate(files):
            it = QTableWidgetItem(c.stem)
            it.setFlags(Qt.ItemFlag.ItemIsEnabled)
            it.setTextAlignment(LEFT)
            if not c.is_standard:
                it.setForeground(QBrush(QColor(theme.MUTED)))
            self.grid.setItem(r, 0, it)
            for k, a in enumerate(p.analytes, 1):
                v = c.concentrations.get(a.name)
                cell = QTableWidgetItem("" if v is None else theme.num(v))
                cell.setTextAlignment(RIGHT)
                cell.setData(Qt.ItemDataRole.UserRole, (r, a.name))
                self.grid.setItem(r, k, cell)
        self.grid.resizeRowsToContents()
        self.grid.blockSignals(False)
        if not files:
            self.grid_msg.setText("Nenhum CSV na pasta dos cromatogramas. Escolha outra pasta "
                                  "ou converta os .cdf do HPLC.")
            set_role(self.grid_msg, None)
            self.grid_msg.show()

    # ------------------------------------------------------------ pastas
    def _pick_chrom(self):
        d = QFileDialog.getExistingDirectory(self, "Pasta dos cromatogramas", self.project.chrom_dir)
        if d:
            self.project.set_chromatogram_dir(d)
            self._structural()

    def _pick_samples(self):
        d = QFileDialog.getExistingDirectory(self, "Pasta das amostras", self.project.sample_dir)
        if d:
            self.project.set_sample_dir(d)
            self._structural()

    def _same_folder(self):
        self.project.set_sample_dir(self.project.chrom_dir)
        self._structural()

    def _convert(self):
        d = QFileDialog.getExistingDirectory(self, "Pasta com os .cdf do HPLC",
                                             os.path.dirname(self.project.config_path))
        if not d:
            return
        n = len([f for f in os.listdir(d) if f.lower().endswith(".cdf")])
        if n == 0:
            self.cdf_status.setText("Essa pasta não tem arquivos .cdf.")
            set_role(self.cdf_status, "warn")
            return
        self.cdf_btn.setEnabled(False)
        self.cdf_status.setText(f"Convertendo {n} arquivos…")
        set_role(self.cdf_status, None)
        job = _Convert(self.project, d)
        job.signals.progress.connect(
            lambda i, tot, nome: self.cdf_status.setText(f"Convertendo {i} de {tot}: {nome}"))
        job.signals.done.connect(self._converted)
        self._job = job
        QThreadPool.globalInstance().start(job)

    def _converted(self, out):
        self.cdf_btn.setEnabled(True)
        self._job = None
        if isinstance(out, Exception):
            self.cdf_status.setText(f"A conversão parou: {out}")
            set_role(self.cdf_status, "warn")
            return
        self.cdf_status.setText(f"{len(out)} CSVs criados em {self.project.chrom_dir}.")
        self._structural()

    # ------------------------------------------------------------ analitos
    def _message(self, widget, text):
        widget.setText(text)
        set_role(widget, "warn")
        widget.setVisible(bool(text))

    def _add_analyte(self):
        name, ok = QInputDialog.getText(self, "Adicionar analito", "Nome do analito:")
        if not ok or not name.strip():
            return
        t, ok = QInputDialog.getDouble(self, "Adicionar analito",
                                       f"Tempo de retenção de {name.strip()} (min):",
                                       10.0, 0.0, 1e4, 2)
        if not ok:
            return
        try:
            self.project.add_analyte(name, t)
        except ValueError as exc:
            self._message(self.an_msg, str(exc))
            return
        self._message(self.an_msg, "")
        self._structural()

    def _remove_analyte(self):
        rows = self.an_table.selectionModel().selectedRows()
        if not rows:
            self._message(self.an_msg, "Selecione na tabela o analito a remover.")
            return
        name = self.an_table.item(rows[0].row(), 0).data(Qt.ItemDataRole.UserRole)
        ans = QMessageBox.question(
            self, "Remover analito",
            f"Remover {name}? As concentrações de {name} nos padrões também saem do projeto.")
        if ans != QMessageBox.StandardButton.Yes:
            return
        self.project.remove_analyte(name)
        self._message(self.an_msg, "")
        self._structural()

    def _on_analyte_edit(self, item):
        old = item.data(Qt.ItemDataRole.UserRole)
        try:
            if item.column() == 0:
                self.project.update_analyte(old, name=item.text())
            else:
                v = parse_number(item.text())
                if v is None or v < 0:
                    raise ValueError("O tempo de retenção precisa ser um número positivo.")
                self.project.update_analyte(old, peak_time=v)
        except ValueError as exc:
            self._message(self.an_msg, str(exc))
            self.refresh()
            return
        self._message(self.an_msg, "")
        self._structural()

    def _on_conc_edit(self, item):
        data = item.data(Qt.ItemDataRole.UserRole)
        if not data:
            return
        r, analyte = data
        chrom = self._grid_files[r]
        try:
            v = parse_number(item.text())
            if v is not None and v <= 0:
                raise ValueError
        except ValueError:
            self._message(self.grid_msg, f"'{item.text()}' não é uma concentração válida para "
                                         f"{analyte} em {chrom.stem}.")
            self.grid.blockSignals(True)
            old = chrom.concentrations.get(analyte)
            item.setText("" if old is None else theme.num(old))
            self.grid.blockSignals(False)
            return
        self._message(self.grid_msg, "")
        self.project.set_concentration(chrom, analyte, v)
        self.grid.blockSignals(True)
        item.setText("" if v is None else theme.num(v))
        name = self.grid.item(r, 0)
        name.setForeground(QBrush(QColor(theme.TEXT if chrom.is_standard else theme.MUTED)))
        self.grid.blockSignals(False)
        self.changed.emit()
        self.structure.emit()

    def _structural(self):
        self.refresh()
        self.changed.emit()
        self.structure.emit()
