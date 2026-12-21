"""Janela principal da GUI nova e o comando ``chroma-app``.

    chroma-app --config examples/padroes_hplc/config.toml

Sem ``--config`` (por exemplo, num executável aberto com duplo clique), a
janela pede o config.toml do projeto.
"""

import argparse
import os
import sys

from PySide6.QtCore import Qt
from PySide6.QtGui import QAction, QKeySequence
from PySide6.QtWidgets import (
    QApplication, QButtonGroup, QFileDialog, QHBoxLayout, QLabel, QMainWindow,
    QMessageBox, QPushButton, QVBoxLayout, QWidget,
)

from chroma.app import theme
from chroma.app.project import Project

STEPS = [("Importar", False), ("Picos", True), ("Curvas", False), ("Quantificar", False)]


def _plural(n, um, varios, zero):
    return zero if n == 0 else f"1 {um}" if n == 1 else f"{n} {varios}"


class MainWindow(QMainWindow):
    def __init__(self, project=None):
        super().__init__()
        self.setWindowTitle("Chroma")
        self.resize(1440, 940)
        self.project = None
        root = QWidget(objectName="root")
        self.layout_ = QVBoxLayout(root)
        self.layout_.setContentsMargins(0, 0, 0, 0)
        self.layout_.setSpacing(10)
        self.layout_.addWidget(self._build_header())
        self.body = None
        self.setCentralWidget(root)

        act = QAction("Abrir projeto…", self, shortcut=QKeySequence.StandardKey.Open)
        act.triggered.connect(self.open_dialog)
        self.addAction(act)
        if project is not None:
            self.set_project(project)

    def _build_header(self):
        w = QWidget()
        h = QHBoxLayout(w)
        h.setContentsMargins(18, 12, 18, 2)
        h.setSpacing(14)
        h.addWidget(self._brand())
        self.project_label = QLabel("")
        self.project_label.setProperty("muted", True)
        h.addWidget(self.project_label)
        h.addStretch(1)
        nav = QWidget()
        nav.setAccessibleName("Etapas")
        n = QHBoxLayout(nav)
        n.setContentsMargins(0, 0, 0, 0)
        n.setSpacing(4)
        group = QButtonGroup(self)
        for i, (name, ready) in enumerate(STEPS, 1):
            b = QPushButton(f"{i}  {name}")
            b.setProperty("step", True)
            b.setCheckable(True)
            b.setEnabled(ready)
            b.setChecked(name == "Picos")
            if not ready:
                b.setToolTip("Esta etapa ainda não existe na GUI nova. "
                             "Use as ferramentas chroma-* ou a GUI antiga (chroma-gui).")
            group.addButton(b)
            n.addWidget(b)
        h.addWidget(nav)
        h.addStretch(1)
        self.counts = QLabel("")
        self.counts.setProperty("muted", True)
        h.addWidget(self.counts)
        open_btn = QPushButton("Abrir projeto")
        open_btn.setToolTip("Abrir o config.toml de outro projeto (Ctrl+O)")
        open_btn.clicked.connect(self.open_dialog)
        h.addWidget(open_btn)
        return w

    def _brand(self):
        lb = QLabel("Chroma")
        lb.setProperty("role", "h1")
        return lb

    # ------------------------------------------------------------------
    def set_project(self, project):
        from chroma.app.bancada import Bancada   # importa pyqtgraph só com janela

        self.project = project
        self.project_label.setText(f"projeto {project.name}")
        self.setWindowTitle(f"Chroma: {project.name}")
        ns, na = len(project.standards), len(project.samples)
        self.counts.setText(
            f"{_plural(ns, 'padrão', 'padrões', 'nenhum padrão')} e "
            f"{_plural(na, 'amostra', 'amostras', 'nenhuma amostra')}")
        if self.body is not None:
            self.layout_.removeWidget(self.body)
            self.body.deleteLater()
        self.body = Bancada(project)
        self.layout_.addWidget(self.body, 1)

    def open_dialog(self):
        start = os.path.dirname(self.project.config_path) if self.project else os.getcwd()
        path = ask_config(self, start)
        if path:
            try:
                self.set_project(Project.load(path))
            except Exception as exc:   # config inválido: avisa e mantém o atual
                QMessageBox.critical(self, "Projeto não abriu",
                                     f"Não foi possível ler {path}:\n\n{exc}")


def ask_config(parent=None, start=None):
    path, _ = QFileDialog.getOpenFileName(
        parent, "Abrir projeto (config.toml)", start or os.getcwd(),
        "Config do Chroma (*.toml);;Todos os arquivos (*)")
    return path or None


def main(argv=None):
    ap = argparse.ArgumentParser(prog="chroma-app", description="GUI nova do Chroma.")
    ap.add_argument("--config", help="config.toml do projeto (sem ele, a janela pergunta)")
    args = ap.parse_args(argv)

    app = QApplication.instance() or QApplication(sys.argv[:1])
    app.setApplicationName("Chroma")
    app.setStyle("Fusion")          # mesmo desenho em qualquer Windows (o estilo
                                    # nativo do 11 põe marcas de destaque nas tabelas)
    app.setFont(theme.ui_font(10))
    app.setStyleSheet(theme.STYLESHEET)

    path = args.config
    if path is None and os.path.isfile("config.toml"):
        path = "config.toml"
    if path is None:
        path = ask_config()
        if not path:
            return 0
    try:
        project = Project.load(path)
    except Exception as exc:
        QMessageBox.critical(None, "Projeto não abriu", f"Não foi possível ler {path}:\n\n{exc}")
        return 1

    win = MainWindow(project)
    win.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
