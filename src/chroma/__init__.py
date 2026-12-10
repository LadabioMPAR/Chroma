"""Chroma — integração e cálculo de áreas de cromatogramas de HPLC.

Módulos:

    config          leitura do config.toml e resolução de caminhos
    models          modelos de pico (registro plugável; gamma + gaussian)
    io              leitura de CDF, leitura/escrita de CSV de cromatograma
    peaks           detecção de picos (presets: prominence e relative_height)
    baseline        correção de linha de base (linear e BEADS)
    fitting         ajuste individual por janela (livre ou com parâmetros travados)
    fitting_global  ajuste global compartilhando k e theta (padrões)
    analysis        calibrar (k,theta) + analisar amostras travadas
    calibration     curvas de calibração lineares por analito
    plotting        gráficos de cromatograma, ajuste, resíduos, baseline e calibração
    cli             ferramentas de linha de comando (chroma-*)

Exemplo::

    from chroma import io, peaks, fitting

    t, y = io.load_chromatogram("amostra.csv")
    idx = peaks.detect_prominence(y, prominence=0.1)
    for pico in fitting.fit_peaks_individual(t, y, idx, model_name="gamma"):
        print(pico["peak_time"], pico["area"], pico["R2"])
"""

from importlib.metadata import PackageNotFoundError, version as _version

from . import (
    config, models, io, peaks, baseline,
    fitting, fitting_global, analysis, calibration, plotting,
)

try:
    __version__ = _version("chroma-hplc")
except PackageNotFoundError:  # rodando direto do código-fonte, sem instalar
    __version__ = "0.0.0+local"

__all__ = [
    "config", "models", "io", "peaks", "baseline",
    "fitting", "fitting_global", "analysis", "calibration", "plotting",
    "__version__",
]
