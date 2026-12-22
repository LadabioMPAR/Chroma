"""Estado de um projeto da GUI: config.toml, cromatogramas, analitos e ajustes.

Não importa nada do Qt, para poder ser testado e reutilizado sozinho. O
projeto É o config.toml, com as mesmas chaves das ferramentas chroma-*:

    [paths].chromatograms            pasta dos CSVs (time, signal)
    [individual_fit]                 modelo, janela, modo e detecção ([.peaks])
    [[calibration.analytes]]         analitos, tempos de retenção e padrões
    [calibration]                    tolerância, intercepto e arquivos de saída
    [quantify]                       pasta das amostras, diluição e saídas
    [peak_edits]                     picos corrigidos à mão (ver chroma.edits)

`save()` grava de volta só o que a GUI controla, preservando os comentários
e o resto do arquivo. Assim a GUI e as ferramentas de linha de comando dão os
mesmos números a partir do mesmo config.
"""

import glob
import os
import re
import tomllib
import warnings
from dataclasses import dataclass, field, replace

import numpy as np
import pandas as pd

from chroma import calibration, config, edits, fitting, io, peaks
from chroma.models import available_models

# Um pico marcado à mão num ombro não tem proeminência própria; o ajuste lida
# com isso, e o aviso do scipy só poluiria o console a cada clique.
warnings.filterwarnings("ignore", message=r"some peaks have a (prominence|width) of 0")

# Okabe-Ito, na ordem de eluição dos analitos (seguras para daltonismo)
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

NEW_CONFIG = '''\
# ============================================================
#  Projeto do Chroma, criado pela GUI (chroma-app).
#  Os caminhos relativos partem da pasta deste arquivo.
#  As mesmas chaves valem para as ferramentas chroma-*.
# ============================================================

[paths]
raw_cdf       = "cdf"
chromatograms = "cromatogramas"
plots         = "saidas/plots"
results       = "saidas/resultados"
summary_csv   = "saidas/resultados/resumo.csv"

[individual_fit]
model        = "gamma"
extra_window = 10
randomize_k  = false

[individual_fit.peaks]
method     = "prominence"
prominence = 0.1
distance   = 1

[[individual_fit.inputs]]
dir = "cromatogramas"

[calibration]
areas_csv      = "saidas/resultados/parametros_ajuste_gamma_cromatogramas.csv"
fit_intercept  = false
peak_tolerance = 0.35
output_csv     = "saidas/resultados/calibracao.csv"
output_txt     = "saidas/resultados/calibracao.txt"
plots_dir      = "saidas/plots/calibracao"

[quantify]
chromatograms_root = "cromatogramas"
curves_txt     = "saidas/resultados/calibracao.txt"
model          = "gamma"
extra_window   = 10
peak_tolerance = 0.35
output_csv     = "saidas/resultados/concentracoes.csv"
plots_subdir   = "quantificacao"

[quantify.peaks]
method     = "prominence"
prominence = 0.1
distance   = 1
'''


def model_names():
    """Modelos registrados, os conhecidos primeiro e na ordem da tela."""
    av = available_models()
    return [m for m in MODEL_ORDER if m in av] + [m for m in av if m not in MODEL_ORDER]


@dataclass
class Analyte:
    name: str
    peak_time: float
    color: str = "#000000"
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
        if self.method == "relative_height":
            return {"method": self.method, "height_rel": self.height_rel,
                    "distance": self.distance}
        return {"method": self.method, "prominence": self.prominence,
                "distance": self.distance}

    def with_(self, **kw):
        return replace(self, **kw)


@dataclass(eq=False)
class Chromatogram:
    path: str
    concentrations: dict = field(default_factory=dict)  # analito -> conc (padrões)
    excluded: set = field(default_factory=set)          # analitos fora da reta
    added: list = field(default_factory=list)           # tempos marcados à mão
    removed: list = field(default_factory=list)         # tempos de picos retirados
    overrides: dict = field(default_factory=dict)       # analito -> tempo ou None
    _data: tuple = None

    @property
    def name(self):
        return os.path.basename(self.path)

    @property
    def stem(self):
        return os.path.splitext(self.name)[0]

    @property
    def is_standard(self):
        return bool(self.concentrations)

    @property
    def has_edits(self):
        return bool(self.added or self.removed or self.overrides)

    def edits_dict(self):
        e = {}
        if self.added:
            e["added"] = list(self.added)
        if self.removed:
            e["removed"] = list(self.removed)
        if self.overrides:
            e["analytes"] = {k: (edits.ABSENT if v is None else v)
                             for k, v in self.overrides.items()}
        return e

    def data(self):
        if self._data is None:
            t, y = io.load_chromatogram(self.path)
            self._data = (np.asarray(t, float), np.asarray(y, float))
        return self._data

    def is_manual(self, index):
        t, _ = self.data()
        return any(int(np.argmin(np.abs(t - a))) == index for a in self.added)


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

    def area_of(self, analyte):
        j = self.peak_of(analyte)
        return float(self.peaks[j]["area"]) if j is not None else float("nan")

    def min_r2(self):
        """Pior R² entre os picos atribuídos a analitos (NaN se nenhum)."""
        r = [self.peaks[j]["R2"] for j, a in enumerate(self.analyte_of) if a]
        return float(np.nanmin(r)) if r else float("nan")


class Project:
    def __init__(self, cfg, config_path):
        self.config_path = os.path.abspath(config_path)
        config.set_base_dir(os.path.dirname(self.config_path))
        self.cfg = cfg
        self.name = os.path.basename(os.path.dirname(self.config_path))
        self.warnings = []
        self.dirty = False
        self._cache = {}
        self._read(cfg)

    @classmethod
    def load(cls, config_path):
        return cls(config.load_config(config_path), config_path)

    @classmethod
    def create(cls, folder, chromatograms=None):
        """Cria um config.toml novo em `folder` e abre o projeto.

        `chromatograms` (opcional) é a pasta dos CSVs; o padrão é
        <folder>/cromatogramas."""
        os.makedirs(folder, exist_ok=True)
        path = os.path.join(folder, config.CONFIG_FILENAME)
        if os.path.exists(path):
            raise FileExistsError(f"Já existe um projeto em {path}.")
        with open(path, "w", encoding="utf-8") as f:
            f.write(NEW_CONFIG)
        p = cls.load(path)
        if chromatograms:
            p.set_chromatogram_dir(chromatograms)
            p.save()
        os.makedirs(p.chrom_dir, exist_ok=True)
        return p

    # ------------------------------------------------------------ leitura
    def _read(self, cfg):
        self.settings = FitSettings.from_config(cfg)
        cal = cfg.get("calibration", {})
        q = cfg.get("quantify", {})
        self.tolerance = float(cal.get("peak_tolerance", q.get("peak_tolerance", 0.35)))
        self.fit_intercept = bool(cal.get("fit_intercept", False))
        self.dilution_factor = float(q.get("dilution_factor", 1.0))
        self.borderline_factor = float(q.get("borderline_factor", 1.0))
        paths = cfg.get("paths", {})
        self.chrom_dir = config.resolve(paths.get("chromatograms", "cromatogramas"))
        root = q.get("chromatograms_root")
        self.sample_dir = config.resolve(root) if root else self.chrom_dir
        self.analytes = [Analyte(a["name"], float(a["peak_time"]), detector=a.get("detector", ""))
                         for a in cal.get("analytes", [])]
        self._recolor()
        self._scan()
        for a in cal.get("analytes", []):
            for pt in a.get("points", []):
                c = self.find(pt["file"])
                if c is None:
                    self.warnings.append(f"{a['name']}: padrão '{pt['file']}' não está em "
                                         f"{self.chrom_dir}.")
                    continue
                c.concentrations[a["name"]] = float(pt["concentration"])
                if pt.get("exclude"):
                    c.excluded.add(a["name"])
        for c in self._files.values():
            e = edits.file_edits(cfg, c.name)
            c.added = [float(t) for t in e.get("added", [])]
            c.removed = [float(t) for t in e.get("removed", [])]
            c.overrides = edits.analyte_overrides(e)

    def _scan(self):
        """Lê as pastas de cromatogramas e de amostras (mantém o que já foi lido)."""
        old = getattr(self, "_files", {})
        files = {}
        for d in dict.fromkeys([self.chrom_dir, self.sample_dir]):
            if not d or not os.path.isdir(d):
                continue
            for p in sorted(glob.glob(os.path.join(d, "*.csv"))
                            + glob.glob(os.path.join(d, "*", "*.csv"))):
                k = os.path.normcase(os.path.abspath(p))
                files[k] = old.get(k) or Chromatogram(os.path.abspath(p))
        self._files = files

    def rescan(self):
        self._scan()
        self.touch()

    def _recolor(self):
        order = sorted(self.analytes, key=lambda a: a.peak_time)
        for k, a in enumerate(order):
            a.color = ANALYTE_COLORS[k % len(ANALYTE_COLORS)]

    def find(self, filename):
        """Cromatograma pelo nome do arquivo (preferindo a pasta dos padrões)."""
        key = os.path.normcase(os.path.basename(filename))
        hits = [c for c in self._files.values() if os.path.normcase(c.name) == key]
        hits.sort(key=lambda c: not os.path.normcase(c.path).startswith(
            os.path.normcase(self.chrom_dir)))
        return hits[0] if hits else None

    # ------------------------------------------------------------ listas
    @property
    def files(self):
        """Todos os cromatogramas da pasta dos padrões (para a etapa Importar)."""
        d = os.path.normcase(self.chrom_dir)
        return [c for c in self._files.values() if os.path.normcase(c.path).startswith(d)]

    @property
    def standards(self):
        return sorted((c for c in self._files.values() if c.is_standard), key=_standard_order)

    @property
    def samples(self):
        """Arquivos da pasta de amostras que não são padrões."""
        return [c for c in self.quant_files if not c.is_standard]

    @property
    def quant_files(self):
        """Tudo o que a etapa Quantificar calcula: os CSVs da pasta de amostras,
        padrões incluídos, como faz a chroma-quantificar."""
        d = os.path.normcase(self.sample_dir)
        return [c for c in self._files.values() if os.path.normcase(c.path).startswith(d)]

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

    # ------------------------------------------------------------ edição
    def touch(self):
        self.dirty = True

    def set_settings(self, settings):
        if settings != self.settings:
            self.settings = settings
            self.dirty = True

    def set_tolerance(self, tol):
        if float(tol) != self.tolerance:
            self.tolerance = float(tol)
            self.dirty = True

    def set_fit_intercept(self, flag):
        if bool(flag) != self.fit_intercept:
            self.fit_intercept = bool(flag)
            self.dirty = True

    def set_dilution(self, factor):
        if float(factor) != self.dilution_factor:
            self.dilution_factor = float(factor)
            self.dirty = True

    def add_analyte(self, name, peak_time):
        name = name.strip()
        if not name:
            raise ValueError("O analito precisa de um nome.")
        if self.analyte(name):
            raise ValueError(f"Já existe um analito chamado {name}.")
        self.analytes.append(Analyte(name, float(peak_time)))
        self._recolor()
        self.dirty = True

    def update_analyte(self, old_name, name=None, peak_time=None):
        a = self.analyte(old_name)
        if a is None:
            return
        if name is not None and name.strip() and name.strip() != old_name:
            name = name.strip()
            if self.analyte(name):
                raise ValueError(f"Já existe um analito chamado {name}.")
            a.name = name
            for c in self._files.values():
                for d in (c.concentrations, c.overrides):
                    if old_name in d:
                        d[name] = d.pop(old_name)
                if old_name in c.excluded:
                    c.excluded.discard(old_name)
                    c.excluded.add(name)
        if peak_time is not None:
            a.peak_time = float(peak_time)
        self._recolor()
        self.dirty = True

    def remove_analyte(self, name):
        self.analytes = [a for a in self.analytes if a.name != name]
        for c in self._files.values():
            c.concentrations.pop(name, None)
            c.overrides.pop(name, None)
            c.excluded.discard(name)
        self._recolor()
        self.dirty = True

    def set_concentration(self, chrom, analyte, value):
        """Concentração de um analito num padrão (None tira o arquivo da curva)."""
        if value is None:
            if chrom.concentrations.pop(analyte, None) is not None:
                chrom.excluded.discard(analyte)
                self.dirty = True
        elif chrom.concentrations.get(analyte) != float(value):
            chrom.concentrations[analyte] = float(value)
            self.dirty = True

    def set_excluded(self, chrom, analyte, excluded):
        if excluded and analyte not in chrom.excluded:
            chrom.excluded.add(analyte)
            self.dirty = True
        elif not excluded and analyte in chrom.excluded:
            chrom.excluded.discard(analyte)
            self.dirty = True

    def set_chromatogram_dir(self, path, samples_too=True):
        same = os.path.normcase(self.sample_dir) == os.path.normcase(self.chrom_dir)
        self.chrom_dir = os.path.abspath(path)
        if samples_too and same:
            self.sample_dir = self.chrom_dir
        self._scan()
        self.dirty = True

    def set_sample_dir(self, path):
        self.sample_dir = os.path.abspath(path)
        self._scan()
        self.dirty = True

    def import_cdf(self, raw_dir, on_progress=None):
        """Converte os .cdf de `raw_dir` para CSVs na pasta dos cromatogramas."""
        criados = io.convert_cdf_folder(raw_dir, self.chrom_dir, on_progress=on_progress)
        self._scan()
        self.dirty = True
        return criados

    # ------------------------------------------------------------ picos
    def peak_indices(self, chrom, settings=None):
        s = settings or self.settings
        t, y = chrom.data()
        found = peaks.detect(y, s.detect_cfg())
        return edits.apply_peak_edits(t, y, found, {"added": chrom.added,
                                                    "removed": chrom.removed})

    def _key(self, chrom, settings, idx):
        an = tuple((a.name, a.peak_time) for a in self.analytes)
        ov = tuple(sorted(chrom.overrides.items(), key=lambda kv: kv[0]))
        return (os.path.normcase(chrom.path), settings, tuple(idx), self.tolerance, an, ov)

    def fit(self, chrom, settings=None):
        """Ajusta (ou devolve do cache) um cromatograma com as opções dadas."""
        s = settings or self.settings
        return self.fit_indices(chrom, s, self.peak_indices(chrom, s))

    def fit_indices(self, chrom, settings, idx):
        """Ajusta com uma lista de picos já decidida. Serve para ajustar em
        segundo plano a partir de uma cópia da lista, sem ler as correções
        enquanto a tela as altera."""
        key = self._key(chrom, settings, idx)
        res = self._cache.get(key)
        if res is None:
            res = self._fit(chrom, settings, list(idx), key)
            self._cache[key] = res
        return res

    def cached(self, chrom, settings=None):
        """O ajuste atual do cromatograma, se já foi feito (sem ajustar)."""
        s = settings or self.settings
        return self._cache.get(self._key(chrom, s, self.peak_indices(chrom, s)))

    def _fit(self, chrom, s, idx, key):
        t, y = chrom.data()
        res = fitting.fit_peaks(
            t, y, idx, mode=s.mode, overlap_threshold=s.overlap_threshold,
            model_name=s.model, extra_window=s.extra_window,
            guess_opts={"randomize_k": s.randomize_k}) if idx else []
        analyte_of = [None] * len(res)
        for name, peak_time in key[4]:
            if name in chrom.overrides:
                if chrom.overrides[name] is None:
                    continue
                j = calibration.find_peak(res, chrom.overrides[name], edits.TIME_MATCH)
            else:
                j = calibration.find_peak(res, peak_time, self.tolerance)
            if j is not None and analyte_of[j] is None:
                analyte_of[j] = name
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

    def add_peak(self, chrom, time_min, snap=8):
        """Marca um pico perto de `time_min` (ver `edits.snap_index`).
        Devolve o índice marcado."""
        t, y = chrom.data()
        i = edits.snap_index(t, y, time_min, snap)
        tol = edits._match_tol(t)
        back = [r for r in chrom.removed if abs(r - t[i]) <= tol]
        if back:
            chrom.removed.remove(back[0])
        elif not chrom.is_manual(i):
            chrom.added.append(round(float(t[i]), 4))
        self.dirty = True
        return i

    def remove_peak(self, chrom, index):
        t, _ = chrom.data()
        mine = [a for a in chrom.added if int(np.argmin(np.abs(t - a))) == index]
        if mine:
            chrom.added.remove(mine[0])
        else:
            chrom.removed.append(round(float(t[index]), 4))
        for name, v in list(chrom.overrides.items()):
            if v is not None and abs(v - t[index]) <= edits.TIME_MATCH:
                del chrom.overrides[name]
        self.dirty = True

    def reset_peaks(self, chrom):
        chrom.added.clear()
        chrom.removed.clear()
        chrom.overrides.clear()
        self.dirty = True

    def assign(self, chrom, peak_index, analyte):
        """Atribui à mão o pico `peak_index` ao `analyte` (None: o pico não é
        de nenhum analito). Um analito tirado do pico fica "ausente" no arquivo."""
        t, _ = chrom.data()
        res = self.fit(chrom)
        j = next((k for k, p in enumerate(res.peaks) if p["peak_index"] == peak_index), None)
        before = res.analyte_of[j] if j is not None else None
        if before == analyte:
            return
        if before:
            chrom.overrides[before] = None
        if analyte:
            chrom.overrides[analyte] = round(float(t[peak_index]), 4)
        self.dirty = True

    def clear_assignment(self, chrom, analyte):
        if chrom.overrides.pop(analyte, "x") != "x":
            self.dirty = True

    # ------------------------------------------------------------ curvas
    def curve_points(self, analyte):
        """Padrões de um analito: [{chrom, conc, area, used, motivo}, ...]."""
        out = []
        for c in self.standards:
            if analyte not in c.concentrations:
                continue
            res = self.fit(c)
            area = res.area_of(analyte)
            motivo = None
            if analyte in c.excluded:
                motivo = "fora da reta"
            elif c.overrides.get(analyte, 0) is None:
                motivo = "analito marcado como ausente"
            elif area != area:
                motivo = "sem pico do analito"
            out.append({"chrom": c, "conc": c.concentrations[analyte], "area": area,
                        "used": motivo is None, "motivo": motivo})
        return out

    def build_curve(self, analyte, settings=None):
        """Curva (registro de calibration.build_curve) ou None (< 2 pontos)."""
        a = self.analyte(analyte)
        if a is None:
            return None
        saved = self.settings
        if settings is not None:
            self.settings = settings
        try:
            pts = [p for p in self.curve_points(analyte) if p["used"]]
        finally:
            self.settings = saved
        if len(pts) < 2:
            return None
        return calibration.build_curve(a.name, a.peak_time, [p["area"] for p in pts],
                                       [p["conc"] for p in pts],
                                       fit_intercept=self.fit_intercept, detector=a.detector)

    def curves(self):
        return [c for c in (self.build_curve(a.name) for a in self.analytes) if c]

    def save_curves(self):
        """Grava calibracao.txt e calibracao.csv onde o config manda.
        Devolve os caminhos gravados."""
        cal = self.cfg.get("calibration", {})
        txt = config.resolve(cal.get("output_txt", "saidas/resultados/calibracao.txt"))
        csv = config.resolve(cal.get("output_csv", "saidas/resultados/calibracao.csv"))
        cs = self.curves()
        if not cs:
            raise ValueError("Nenhuma curva com 2 ou mais padrões para gravar.")
        for p in (txt, csv):
            os.makedirs(os.path.dirname(p), exist_ok=True)
        calibration.save_txt(txt, cs)
        pd.DataFrame(cs).to_csv(csv, index=False)
        return [txt, csv]

    # ------------------------------------------------------------ quantificar
    def quantify(self, chrom, curves=None):
        curves = self.curves() if curves is None else curves
        res = self.fit(chrom)
        return calibration.quantify(res.peaks, curves, self.tolerance,
                                    dilution_factor=self.dilution_factor,
                                    borderline_factor=self.borderline_factor,
                                    overrides=chrom.overrides)

    def quant_table(self, curves=None):
        """Tabela no formato do concentracoes.csv da chroma-quantificar."""
        curves = self.curves() if curves is None else curves
        linhas = []
        for c in self.quant_files:
            linha = {"arquivo": c.name}
            for r in self.quantify(c, curves):
                an = r["analito"]
                linha[an] = r["concentracao"]
                linha[f"{an}_faixa"] = calibration.ROTULO_FAIXA[r["status"]]
                if r["status"] not in ("ausente", "retirado"):
                    linha[f"{an}_area"] = r["area"]
                    linha[f"{an}_x_menor_padrao"] = r["x_menor_padrao"]
            linhas.append(linha)
        colunas = ["arquivo"]
        for cv in curves:
            an = cv["analito"]
            colunas += [an, f"{an}_area", f"{an}_x_menor_padrao", f"{an}_faixa"]
        df = pd.DataFrame(linhas)
        return df.reindex(columns=[c for c in colunas if c in df.columns])

    def export_path(self):
        q = self.cfg.get("quantify", {})
        return config.resolve(q.get("output_csv", "saidas/resultados/concentracoes.csv"))

    def export_quant(self, path=None):
        path = path or self.export_path()
        os.makedirs(os.path.dirname(path), exist_ok=True)
        self.quant_table().to_csv(path, index=False)
        return path

    # ------------------------------------------------------------ gravar
    def _rel(self, path):
        base = os.path.dirname(self.config_path)
        try:
            r = os.path.relpath(path, base)
        except ValueError:          # outro drive no Windows
            return path.replace("\\", "/")
        return r.replace("\\", "/")

    def save(self):
        """Grava no config.toml o que a GUI controla, preservando o resto."""
        import tomlkit

        with open(self.config_path, encoding="utf-8", newline="") as f:
            doc = tomlkit.parse(f.read())
        s = self.settings

        def table(parent, key):
            if key not in parent:
                parent[key] = tomlkit.table()
            return parent[key]

        def put(t, key, value):
            if t.get(key) != value:
                t[key] = value

        paths = table(doc, "paths")
        chrom_rel = self._rel(self.chrom_dir)
        put(paths, "chromatograms", chrom_rel)

        for sec in ("individual_fit", "quantify"):
            t = table(doc, sec)
            put(t, "model", s.model)
            put(t, "extra_window", s.extra_window)
            if s.mode != "individual" or "fit_mode" in t:
                put(t, "fit_mode", s.mode)
            if s.mode == "cluster" or "overlap_threshold" in t:
                put(t, "overlap_threshold", s.overlap_threshold)
            pk = table(t, "peaks")
            for k, v in s.detect_cfg().items():
                put(pk, k, v)
        fit = doc["individual_fit"]
        put(fit, "randomize_k", s.randomize_k)
        inputs = fit.get("inputs")
        if inputs is not None and len(inputs) == 1:
            put(inputs[0], "dir", chrom_rel)
        elif inputs is None and "input_dir" not in fit:
            aot = tomlkit.aot()
            aot.append(tomlkit.table())
            aot[0]["dir"] = chrom_rel
            fit["inputs"] = aot

        q = doc["quantify"]
        put(q, "chromatograms_root", self._rel(self.sample_dir))
        put(q, "peak_tolerance", self.tolerance)
        if self.dilution_factor != 1.0 or "dilution_factor" in q:
            put(q, "dilution_factor", self.dilution_factor)

        cal = table(doc, "calibration")
        put(cal, "peak_tolerance", self.tolerance)
        put(cal, "fit_intercept", self.fit_intercept)
        # o CSV de áreas da chroma-ajuste leva o modelo no nome
        if "areas_csv" in cal:
            novo = re.sub(r"parametros_ajuste_[A-Za-z0-9]+_", f"parametros_ajuste_{s.model}_",
                          str(cal["areas_csv"]))
            put(cal, "areas_csv", novo)

        analytes = []
        for a in self.analytes:
            pts = []
            for c in self.standards:
                if a.name in c.concentrations:
                    pt = {"file": c.name, "concentration": c.concentrations[a.name]}
                    if a.name in c.excluded:
                        pt["exclude"] = True
                    pts.append(pt)
            d = {"name": a.name, "peak_time": a.peak_time}
            if a.detector:
                d["detector"] = a.detector
            d["points"] = pts
            analytes.append(d)
        existing = cal.get("analytes")
        if existing is not None and not _same_analytes(_plain(existing), analytes):
            # edita no lugar (mantém comentários e formatação): tira os que
            # saíram, atualiza os que ficaram e acrescenta os novos no fim
            wanted = {d["name"]: d for d in analytes}
            for k in reversed(range(len(existing))):
                if existing[k].get("name") not in wanted:
                    del existing[k]
            have = [t.get("name") for t in existing]
            for t in existing:
                d = wanted[t["name"]]
                put(t, "peak_time", _numval(d["peak_time"]))
                if d.get("detector") or "detector" in t:
                    put(t, "detector", d.get("detector", ""))
                _update_points(t, d["points"])
            for d in analytes:
                if d["name"] not in have:
                    _append_keeping_trailer(existing, _analyte_table(d))
        elif existing is None and analytes:
            aot = tomlkit.aot()
            for d in analytes:
                aot.append(_analyte_table(d))
            cal["analytes"] = aot

        edits_now = {c.name: c.edits_dict() for c in self._files.values() if c.has_edits}
        if _plain(doc.get("peak_edits", {})) != edits_now:
            if "peak_edits" in doc:
                del doc["peak_edits"]
            if edits_now:
                pe = tomlkit.table(is_super_table=True)
                for name in sorted(edits_now, key=str.lower):
                    t = tomlkit.table()
                    for k, v in edits_now[name].items():
                        if k == "analytes":
                            it = tomlkit.inline_table()
                            it.update(v)
                            t[k] = it
                        else:
                            t[k] = v
                    pe[name] = t
                doc["peak_edits"] = pe

        text = tomlkit.dumps(doc)
        tomllib.loads(text)                   # nunca grava um config ilegível
        with open(self.config_path, "w", encoding="utf-8", newline="") as f:
            f.write(text)
        self.cfg = tomllib.loads(text)
        self.dirty = False


def _numval(v):
    """3.0 vira 3 no arquivo, como o usuário escreveria."""
    if isinstance(v, float) and v.is_integer():
        return int(v)
    return v


def _points_array(points):
    import tomlkit
    arr = tomlkit.array()
    arr.multiline(True)
    for pt in points:
        it = tomlkit.inline_table()
        for k, v in pt.items():
            it[k] = _numval(v)
        arr.append(it)
    return arr


def _append_keeping_trailer(aot, table):
    """Acrescenta `table` ao fim do array de tabelas, levando junto os
    comentários que estavam no fim da última tabela (no TOML eles pertencem
    à seção seguinte, mas o tomlkit os guarda na anterior)."""
    from tomlkit.items import Comment, Whitespace
    trailer = []
    if len(aot):
        body = aot[-1].value.body
        while body and body[-1][0] is None and isinstance(body[-1][1], (Comment, Whitespace)):
            trailer.insert(0, body.pop())
        body.append((None, Whitespace("\n")))     # linha em branco antes da nova
    aot.append(table)
    aot[-1].value.body.extend(trailer)


def _analyte_table(d):
    import tomlkit
    t = tomlkit.table()
    for k in ("name", "peak_time", "detector"):
        if k in d:
            t[k] = _numval(d[k])
    t["points"] = _points_array(d["points"])
    return t


def _same_analytes(cur, analytes):
    if [t.get("name") for t in cur] != [d["name"] for d in analytes]:
        return False
    for t, d in zip(cur, analytes):
        if (float(t.get("peak_time", 0)) != float(d["peak_time"])
                or (t.get("detector") or "") != (d.get("detector") or "")
                or not _same_points(t.get("points", []), d["points"])):
            return False
    return True


def _point_key(pt):
    return os.path.normcase(str(pt["file"]))


def _same_points(cur, points):
    """Mesmos pontos, em qualquer ordem (a ordem no arquivo é do usuário)."""
    norm = lambda pts: sorted((_point_key(p), float(p["concentration"]), bool(p.get("exclude")))
                              for p in pts)
    return norm(cur) == norm(points)


def _update_points(table, points):
    """Atualiza a lista `points` de um analito no lugar: muda só os pontos que
    mudaram, tira os que saíram e acrescenta os novos no fim, mantendo a ordem
    e o alinhamento que o usuário escreveu."""
    cur = table.get("points")
    if cur is None:
        table["points"] = _points_array(points)
        return
    if _same_points(_plain(cur), points):
        return
    wanted = {_point_key(pt): pt for pt in points}
    for k in reversed(range(len(cur))):
        if _point_key(cur[k]) not in wanted:
            del cur[k]
    have = set()
    for it in cur:
        pt = wanted[_point_key(it)]
        have.add(_point_key(it))
        if float(it.get("concentration")) != float(pt["concentration"]):
            it["concentration"] = _numval(pt["concentration"])
        if pt.get("exclude") and not it.get("exclude"):
            it["exclude"] = True
        elif not pt.get("exclude") and "exclude" in it:
            del it["exclude"]
    for pt in points:
        if _point_key(pt) not in have:
            cur.append(_points_array([pt])[0])


def _plain(obj):
    """Valor do tomlkit como dict/list Python comum (para comparar)."""
    if hasattr(obj, "unwrap"):
        return obj.unwrap()
    return obj


def _standard_order(c):
    """Padrões agrupados pelo analito e, dentro dele, pela concentração."""
    if c.concentrations:
        an, conc = min(c.concentrations.items())
        return (an, conc, c.name.lower())
    return ("", 0.0, c.name.lower())
