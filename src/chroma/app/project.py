"""Estado de um projeto da GUI: config.toml, cromatogramas, analitos e ajustes.

Não importa nada do Qt, para poder ser testado e reutilizado sozinho. As
chaves do config são as mesmas das ferramentas chroma-*:

    [paths].chromatograms            pasta dos CSVs (time, signal)
    [individual_fit]                 modelo, janela, modo e detecção ([.peaks])
    [[calibration.analytes]]         analitos, tempos de retenção e padrões
    [calibration].peak_tolerance     tolerância para casar analito e pico
    [quantify].chromatograms_root    pasta das amostras
"""

import glob
import os
import warnings
from dataclasses import dataclass, field, replace

import numpy as np

from chroma import calibration, config, fitting, io, peaks
from chroma.models import available_models

# Um pico marcado à mão num ombro não tem proeminência própria; o ajuste lida
# com isso, e o aviso do scipy só poluiria o console a cada clique.
warnings.filterwarnings("ignore", message=r"some peaks have a (prominence|width) of 0")

# Okabe-Ito, na ordem dos analitos do config (seguras para daltonismo)
ANALYTE_COLORS = ["#0072B2", "#E69F00", "#009E73", "#CC79A7",
                  "#56B4E9", "#D55E00", "#F0E442", "#000000"]

# ordem em que os modelos aparecem na tela
MODEL_ORDER = ["gamma", "gaussian", "emg", "egh"]

MODEL_INFO = {
    "gamma": "Distribuição gama a partir do início t₀. Área analítica igual a A.",
    "gaussian": "Simétrica. Não acompanha a cauda dos picos de açúcar no RID.",
    "emg": "Gaussiana com cauda exponencial. Área analítica igual a A.",
    "egh": "Híbrida exponencial-gaussiana. Área por integração numérica.",
}


@dataclass
class Analyte:
    name: str
    peak_time: float
    color: str
    detector: str = ""


@dataclass(frozen=True)
class FitSettings:
    """Opções de detecção e ajuste, como em [individual_fit] do config."""
    model: str = "gamma"
    method: str = "prominence"
    prominence: float = 0.1
    height_rel: float = 0.1
    distance: int = 1
    extra_window: int = 10
    mode: str = "individual"          # "individual" (um a um) ou "cluster" (juntos)
    overlap_threshold: float = 0.05
    randomize_k: bool = False

    @classmethod
    def from_config(cls, cfg):
        f = cfg.get("individual_fit", {})
        p = f.get("peaks", {})
        d = cls()
        return cls(
            model=f.get("model", d.model),
            method=p.get("method", d.method),
            prominence=float(p.get("prominence", d.prominence)),
            height_rel=float(p.get("height_rel", d.height_rel)),
            distance=int(p.get("distance", d.distance)),
            extra_window=int(f.get("extra_window", d.extra_window)),
            mode=f.get("fit_mode", d.mode),
            overlap_threshold=float(f.get("overlap_threshold", d.overlap_threshold)),
            # A GUI reajusta a cada clique: chute aleatório faria a área mudar
            # sem o usuário mexer em nada, então o padrão aqui é False.
            randomize_k=bool(f.get("randomize_k", False)),
        )

    def detect_cfg(self):
        return {"method": self.method, "prominence": self.prominence,
                "height_rel": self.height_rel, "distance": self.distance}

    def with_(self, **kw):
        return replace(self, **kw)


@dataclass
class Chromatogram:
    path: str
    role: str                                  # "padrao" ou "amostra"
    concentrations: dict = field(default_factory=dict)   # analito -> conc (padrões)
    added: set = field(default_factory=set)    # índices marcados à mão
    removed: set = field(default_factory=set)  # índices detectados e retirados
    _data: tuple = None

    @property
    def name(self):
        return os.path.basename(self.path)

    @property
    def stem(self):
        return os.path.splitext(self.name)[0]

    def data(self):
        if self._data is None:
            t, y = io.load_chromatogram(self.path)
            self._data = (np.asarray(t, float), np.asarray(y, float))
        return self._data


@dataclass
class FitResult:
    """Ajuste de um cromatograma com um conjunto de opções."""
    settings: FitSettings
    peak_indices: list
    peaks: list                     # saída de fitting.fit_peaks
    analyte_of: list                # analito atribuído a cada pico (ou None)
    total: np.ndarray               # soma das curvas + linha de base local
    residual: np.ndarray            # sinal - total

    def peak_of(self, analyte):
        try:
            return self.analyte_of.index(analyte)
        except ValueError:
            return None

    def min_r2(self):
        """Pior R² entre os picos atribuídos a analitos (NaN se nenhum)."""
        r = [self.peaks[j]["R2"] for j, a in enumerate(self.analyte_of) if a]
        return float(np.nanmin(r)) if r else float("nan")


class Project:
    def __init__(self, cfg, config_path):
        self.cfg = cfg
        self.config_path = os.path.abspath(config_path)
        self.name = os.path.basename(os.path.dirname(self.config_path))
        self.settings = FitSettings.from_config(cfg)
        self.tolerance = float(cfg.get("calibration", {}).get("peak_tolerance", 0.35))
        cal = cfg.get("calibration", {}).get("analytes", [])
        # cores na ordem de eluição: no gráfico elas vão da esquerda para a direita
        order = sorted(range(len(cal)), key=lambda i: float(cal[i]["peak_time"]))
        color = {i: ANALYTE_COLORS[k % len(ANALYTE_COLORS)] for k, i in enumerate(order)}
        self.analytes = [Analyte(a["name"], float(a["peak_time"]), color[i], a.get("detector", ""))
                         for i, a in enumerate(cal)]
        self.standards, self.samples = self._find_chromatograms()
        self._cache = {}

    @classmethod
    def load(cls, config_path):
        return cls(config.load_config(config_path), config_path)

    # --------------------------------------------------------------
    def _find_chromatograms(self):
        paths = self.cfg.get("paths", {})
        chrom_dir = config.resolve(paths.get("chromatograms", "."))
        csvs = sorted(glob.glob(os.path.join(chrom_dir, "*.csv"))
                      + glob.glob(os.path.join(chrom_dir, "*", "*.csv")))
        by_name = {}
        for p in csvs:
            by_name.setdefault(os.path.normcase(os.path.basename(p)), p)

        std = {}
        for a in self.cfg.get("calibration", {}).get("analytes", []):
            for pt in a.get("points", []):
                key = os.path.normcase(os.path.basename(pt["file"]))
                p = by_name.get(key)
                if p is None:
                    continue
                c = std.setdefault(os.path.normcase(p), Chromatogram(p, "padrao"))
                c.concentrations[a["name"]] = float(pt["concentration"])
        standards = sorted(std.values(), key=_standard_order)

        q = self.cfg.get("quantify", {})
        root = q.get("chromatograms_root")
        samples = []
        if root:
            d = config.resolve(root)
            for p in sorted(glob.glob(os.path.join(d, "*.csv"))
                            + glob.glob(os.path.join(d, "*", "*.csv"))):
                if os.path.normcase(p) not in std:
                    samples.append(Chromatogram(p, "amostra"))
        return standards, samples

    @property
    def chromatograms(self):
        return self.standards + self.samples

    def analyte(self, name):
        return next((a for a in self.analytes if a.name == name), None)

    def analyte_window(self, pad=1.2):
        """Faixa de tempo que mostra todos os analitos (None se não houver)."""
        if not self.analytes:
            return None
        ts = [a.peak_time for a in self.analytes]
        return min(ts) - pad, max(ts) + pad

    # --------------------------------------------------------------
    def peak_indices(self, chrom, settings=None):
        s = settings or self.settings
        _, y = chrom.data()
        found = set(int(i) for i in peaks.detect(y, s.detect_cfg()))
        return sorted((found - chrom.removed) | chrom.added)

    def fit(self, chrom, settings=None):
        """Ajusta (ou devolve do cache) um cromatograma com as opções dadas."""
        s = settings or self.settings
        return self.fit_indices(chrom, s, self.peak_indices(chrom, s))

    def fit_indices(self, chrom, settings, idx):
        """Ajusta com uma lista de picos já decidida. Serve para ajustar em
        segundo plano a partir de uma cópia da lista, sem ler `added` e
        `removed` enquanto a tela os altera."""
        key = (os.path.normcase(chrom.path), settings, tuple(idx))
        if key not in self._cache:
            self._cache[key] = self._fit(chrom, settings, list(idx))
        return self._cache[key]

    def cached(self, chrom, settings=None):
        """O ajuste atual do cromatograma, se já foi feito (sem ajustar)."""
        s = settings or self.settings
        key = (os.path.normcase(chrom.path), s, tuple(self.peak_indices(chrom, s)))
        return self._cache.get(key)

    def _fit(self, chrom, s, idx):
        t, y = chrom.data()
        if idx:
            res = fitting.fit_peaks(
                t, y, idx, mode=s.mode, overlap_threshold=s.overlap_threshold,
                model_name=s.model, extra_window=s.extra_window,
                guess_opts={"randomize_k": s.randomize_k})
        else:
            res = []
        analyte_of = [None] * len(res)
        for an in self.analytes:
            j = calibration.find_peak(res, an.peak_time, self.tolerance)
            if j is not None and analyte_of[j] is None:
                analyte_of[j] = an.name
        total = np.zeros_like(t)
        for pr in res:
            if pr["success"]:
                total = total + pr["curve"]
        total = total + fitting.local_baseline_curve(t, res)
        return FitResult(s, idx, res, analyte_of, total, y - total)

    def compare_models(self, chrom, peak_index):
        """O pico `peak_index` (índice no sinal) ajustado com cada modelo,
        mantendo as demais opções. Devolve [(modelo, área, R²), ...]."""
        out = []
        for m in model_names():
            r = self.fit(chrom, self.settings.with_(model=m))
            pr = next((p for p in r.peaks if p["peak_index"] == peak_index), None)
            out.append((m, pr["area"] if pr else float("nan"),
                        pr["R2"] if pr else float("nan")))
        return out

    # --------------------------------------------------------------
    def add_peak(self, chrom, time_min, snap=8):
        """Marca um pico perto de `time_min`: vai para o máximo local do sinal
        a até `snap` pontos do clique. Sem máximo local por perto (clique num
        ombro ou na cauda), fica no ponto clicado. Devolve o índice marcado."""
        t, y = chrom.data()
        i = int(np.argmin(np.abs(t - time_min)))
        lo, hi = max(0, i - snap), min(len(y), i + snap + 1)
        k = lo + int(np.argmax(y[lo:hi]))
        if lo < k < hi - 1 or k in (0, len(y) - 1):
            i = k
        if i in chrom.removed:
            chrom.removed.discard(i)
        else:
            chrom.added.add(i)
        return i

    def remove_peak(self, chrom, index):
        if index in chrom.added:
            chrom.added.discard(index)
        else:
            chrom.removed.add(index)

    def reset_peaks(self, chrom):
        chrom.added.clear()
        chrom.removed.clear()


def model_names():
    """Modelos registrados, os conhecidos primeiro e na ordem da tela."""
    av = available_models()
    return [m for m in MODEL_ORDER if m in av] + [m for m in av if m not in MODEL_ORDER]


def _standard_order(c):
    """Padrões agrupados pelo analito e, dentro dele, pela concentração."""
    if c.concentrations:
        an, conc = min(c.concentrations.items())
        return (an, conc, c.name.lower())
    return ("", 0.0, c.name.lower())
