"""GUI nova do Chroma (PySide6 + pyqtgraph).

Rode com ``chroma-app --config pasta/config.toml`` (ou ``python -m chroma.app``).
Sem ``--config``, a janela pede o arquivo.

O estado do projeto e os ajustes ficam em `project`, que não depende do Qt;
as telas só desenham e repassam o que o usuário faz.
"""
