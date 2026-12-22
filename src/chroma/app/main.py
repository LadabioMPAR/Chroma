"""Janela principal da GUI nova e o comando ``chroma-app``.

    chroma-app --config examples/padroes_hplc/config.toml

Sem ``--config`` (por exemplo, num executável aberto com duplo clique), a
janela pergunta se é para abrir um projeto existente ou criar um novo.
"""

import argparse
import os
import sys
import traceback

from PySide6.QtGui import QAction, QKeySequence
from PySide6.QtWidgets import (
    QApplication, QButtonGroup, QFileDialog, QHBoxLayout, QLabel, QMainWindow, QMessageBox,
    QPushButton, QStackedWidget, QVBoxLayout, QWidget,
)

from chroma.app import theme
from chroma.app.project import Project
from chroma.app.widgets import bold_min_width

STEPS = ["Importar", "Picos", "Curvas", "Quantificar"]
IMPORTAR, PICOS, CURVAS, QUANTIFICAR = range(4)


def _plural(n, um, varios, zero):
    return zero if n == 0 else f"1 {um}" if n == 1 else f"{n} {varios}"


class MainWindow(QMainWindow):
    def __init__(self, project=None):
        super().__init__()
        self.setWindowTitle("Chroma")
        self.resize(1440, 940)
        self.project = None
        self.screens = []
        self._stale = set()
        root = QWidget(objectName="root")
        lay = QVBoxLayout(root)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(10)
        lay.addWidget(self._build_header())
        self.stack = QStackedWidget()
        lay.addWidget(self.stack, 1)
        self.setCentralWidget(root)

        for text, seq, slot in [("Abrir projeto…", QKeySequence.StandardKey.Open, self.open_dialog),
                                ("Salvar", QKeySequence.StandardKey.Save, self.save),
                                ("Novo projeto…", QKeySequence.StandardKey.New, self.new_dialog)]:
            act = QAction(text, self, shortcut=seq)
            act.triggered.connect(slot)
            self.addAction(act)
        if project is not None:
            self.set_project(project)

    # ------------------------------------------------------------ cabeçalho
    def _build_header(self):
        w = QWidget()
        h = QHBoxLayout(w)
        h.setContentsMargins(18, 12, 18, 2)
        h.setSpacing(12)
        brand = QLabel("Chroma")
        brand.setProperty("role", "h1")
        h.addWidget(brand)
        self.project_label = QLabel("")
        self.project_label.setProperty("muted", True)
        h.addWidget(self.project_label)
        h.addStretch(1)
        nav = QWidget()
        nav.setAccessibleName("Etapas")
        n = QHBoxLayout(nav)
        n.setContentsMargins(0, 0, 0, 0)
        n.setSpacing(4)
        self.step_group = QButtonGroup(self)
        self.step_buttons = []
        for i, name in enumerate(STEPS):
            b = QPushButton(f"{i + 1}  {name}")
            b.setProperty("step", True)
            b.setCheckable(True)
            b.setShortcut(f"Ctrl+{i + 1}")
            b.setToolTip(f"{name} (Ctrl+{i + 1})")
            b.clicked.connect(lambda _=False, k=i: self.go(k))
            bold_min_width(b, 30)
            self.step_group.addButton(b)
            self.step_buttons.append(b)
            n.addWidget(b)
        h.addWidget(nav)
        h.addStretch(1)
        self.counts = QLabel("")
        self.counts.setProperty("muted", True)
        h.addWidget(self.counts)
        self.unsaved = QLabel("Alterações não salvas")
        self.unsaved.setProperty("role", "warn")
        self.unsaved.hide()
        h.addWidget(self.unsaved)
        self.save_btn = QPushButton("Salvar")
        self.save_btn.setToolTip("Gravar no config.toml do projeto (Ctrl+S)")
        self.save_btn.clicked.connect(self.save)
        h.addWidget(self.save_btn)
        for text, tip, slot in [("Novo", "Criar um projeto numa pasta (Ctrl+N)", self.new_dialog),
                                ("Abrir", "Abrir o config.toml de outro projeto (Ctrl+O)",
                                 self.open_dialog)]:
            b = QPushButton(text)
            b.setToolTip(tip)
            b.clicked.connect(slot)
            h.addWidget(b)
        return w

    def _update_header(self):
        p = self.project
        if p is None:
            return
        self.project_label.setText(f"projeto {p.name}")
        self.setWindowTitle(f"Chroma: {p.name}{' *' if p.dirty else ''}")
        ns, na = len(p.standards), len(p.samples)
        self.counts.setText(
            f"{_plural(ns, 'padrão', 'padrões', 'nenhum padrão')} e "
            f"{_plural(na, 'amostra', 'amostras', 'nenhuma amostra')}")
        self.unsaved.setVisible(p.dirty)
        self.save_btn.setProperty("primary", p.dirty)
        self.save_btn.style().unpolish(self.save_btn)
        self.save_btn.style().polish(self.save_btn)

    # ------------------------------------------------------------ projeto
    def set_project(self, project):
        from chroma.app.bancada import Bancada          # importa pyqtgraph só com janela
        from chroma.app.curvas import Curvas
        from chroma.app.importar import Importar
        from chroma.app.quantificar import Quantificar

        if self.screens:
            self.bancada.wait_fits()
        for s in self.screens:
            self.stack.removeWidget(s)
            s.deleteLater()
        self.project = project
        self.importar = Importar(project)
        self.bancada = Bancada(project)
        self.curvas = Curvas(project)
        self.quant = Quantificar(project)
        self.screens = [self.importar, self.bancada, self.curvas, self.quant]
        self._stale = set()
        for s in self.screens:
            self.stack.addWidget(s)
            s.changed.connect(lambda src=s: self._on_changed(src))
        self.importar.structure.connect(lambda: self._stale.add(PICOS))
        self.curvas.openFile.connect(self._open_in_bancada)
        self.quant.openFile.connect(self._open_in_bancada)
        self.curvas.goImport.connect(lambda: self.go(IMPORTAR))
        self.quant.goCurves.connect(lambda: self.go(CURVAS))
        self._update_header()
        self.go(PICOS if project.standards else IMPORTAR)

    def _on_changed(self, source):
        idx = self.screens.index(source)
        self._stale.update(k for k in range(len(self.screens)) if k != idx)
        self._update_header()

    def go(self, k):
        """Mostra a etapa `k`. A bancada só é refeita se algo mudou fora dela;
        as outras etapas são recalculadas sempre (é rápido: os ajustes ficam
        em cache)."""
        self.step_buttons[k].setChecked(True)
        if k == PICOS:
            if k in self._stale:
                self.bancada.reload()
        else:
            if k in (CURVAS, QUANTIFICAR):
                self.bancada.wait_fits()
            self.screens[k].refresh()
        self._stale.discard(k)
        self.stack.setCurrentIndex(k)
        self._update_header()

    def _open_in_bancada(self, chrom, peak_index):
        self.go(PICOS)
        self.bancada.open_file(chrom, peak_index)

    def save(self):
        if self.project is None:
            return
        try:
            self.project.save()
        except Exception as exc:
            QMessageBox.critical(self, "Não foi possível salvar",
                                 f"O config.toml não foi alterado.\n\n{exc}")
            return
        self._update_header()

    def _confirm_discard(self):
        """True se pode seguir (salvou, descartou ou não havia alterações)."""
        if self.project is None or not self.project.dirty:
            return True
        ans = QMessageBox.question(
            self, "Alterações não salvas",
            f"O projeto {self.project.name} tem alterações que não estão no config.toml. "
            "Salvar antes?",
            QMessageBox.StandardButton.Save | QMessageBox.StandardButton.Discard
            | QMessageBox.StandardButton.Cancel)
        if ans == QMessageBox.StandardButton.Save:
            self.save()
            return not self.project.dirty
        return ans == QMessageBox.StandardButton.Discard

    def open_dialog(self):
        if not self._confirm_discard():
            return
        start = os.path.dirname(self.project.config_path) if self.project else os.getcwd()
        path = ask_config(self, start)
        if path:
            try:
                self.set_project(Project.load(path))
            except Exception as exc:   # config inválido: avisa e mantém o atual
                QMessageBox.critical(self, "Projeto não abriu",
                                     f"Não foi possível ler {path}:\n\n{exc}")

    def new_dialog(self):
        if not self._confirm_discard():
            return
        project = ask_new_project(self)
        if project is not None:
            self.set_project(project)

    def closeEvent(self, ev):
        if self._confirm_discard():
            if self.screens:
                self.bancada.wait_fits()
            ev.accept()
        else:
            ev.ignore()


def ask_config(parent=None, start=None):
    path, _ = QFileDialog.getOpenFileName(
        parent, "Abrir projeto (config.toml)", start or os.getcwd(),
        "Config do Chroma (*.toml);;Todos os arquivos (*)")
    return path or None


def ask_new_project(parent=None):
    d = QFileDialog.getExistingDirectory(
        parent, "Pasta do novo projeto (o config.toml será criado nela)", os.getcwd())
    if not d:
        return None
    try:
        return Project.create(d)
    except FileExistsError:
        ans = QMessageBox.question(parent, "Já existe um projeto",
                                   "Essa pasta já tem um config.toml. Abrir esse projeto?")
        if ans == QMessageBox.StandardButton.Yes:
            return Project.load(os.path.join(d, "config.toml"))
    except OSError as exc:
        QMessageBox.critical(parent, "Projeto não criado", str(exc))
    return None


def _start_dialog():
    box = QMessageBox()
    box.setWindowTitle("Chroma")
    box.setText("Abrir um projeto existente (config.toml) ou criar um novo?")
    abrir = box.addButton("Abrir projeto…", QMessageBox.ButtonRole.AcceptRole)
    novo = box.addButton("Novo projeto…", QMessageBox.ButtonRole.ActionRole)
    box.addButton("Sair", QMessageBox.ButtonRole.RejectRole)
    box.exec()
    if box.clickedButton() is abrir:
        path = ask_config()
        return Project.load(path) if path else None
    if box.clickedButton() is novo:
        return ask_new_project()
    return None


def _excepthook(exc_type, exc, tb):
    """Erro inesperado: mostra numa janela em vez de fechar o programa calado."""
    text = "".join(traceback.format_exception(exc_type, exc, tb))
    sys.stderr.write(text)
    if QApplication.instance() is not None:
        QMessageBox.critical(None, "Erro inesperado",
                             f"{exc}\n\nDetalhes técnicos:\n{text[-2500:]}")


def setup_app():
    """QApplication com o estilo da GUI (usado por main e pelos testes)."""
    app = QApplication.instance() or QApplication(sys.argv[:1])
    app.setApplicationName("Chroma")
    app.setStyle("Fusion")          # mesmo desenho em qualquer Windows (o estilo
                                    # nativo do 11 põe marcas de destaque nas tabelas)
    app.setFont(theme.ui_font(10))
    app.setStyleSheet(theme.STYLESHEET)
    return app


def main(argv=None):
    ap = argparse.ArgumentParser(prog="chroma-app", description="GUI nova do Chroma.")
    ap.add_argument("--config", help="config.toml do projeto (sem ele, a janela pergunta)")
    args = ap.parse_args(argv)

    app = setup_app()
    sys.excepthook = _excepthook

    path = args.config
    if path is None and os.path.isfile("config.toml"):
        path = "config.toml"
    try:
        project = Project.load(path) if path else _start_dialog()
    except Exception as exc:
        QMessageBox.critical(None, "Projeto não abriu", f"Não foi possível ler {path}:\n\n{exc}")
        return 1
    if project is None:
        return 0

    win = MainWindow(project)
    win.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
