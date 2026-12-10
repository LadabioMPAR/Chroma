"""Modelos de pico — registro plugável.

Cada modelo descreve:
    - `param_names`: nomes ordenados dos parâmetros;
    - `function(t, *params)`: a curva do pico;
    - `area(*params)`: área analítica (ou None -> integra numericamente);
    - `initial_guess(...)` e `bounds(...)`: chutes/limites para o ajuste individual.

Modelos disponíveis: `gamma` (idêntico aos scripts originais), `gaussian`,
`emg` (Gaussiana modificada exponencialmente) e `egh` (híbrida
exponencial-Gaussiana). Para adicionar outro, basta criar uma subclasse de
`PeakModel` decorada com `@register_model("nome")`.
"""

import numpy as np
from scipy.special import erfc, erfcx
from scipy.special import gamma as _gamma_fn

_REGISTRY = {}


def register_model(name):
    def deco(cls):
        _REGISTRY[name] = cls
        cls.name = name
        return cls
    return deco


def get_model(name):
    if name not in _REGISTRY:
        raise KeyError(
            f"Modelo '{name}' não registrado. Disponíveis: {sorted(_REGISTRY)}"
        )
    return _REGISTRY[name]()


def available_models():
    return sorted(_REGISTRY)


class PeakModel:
    """Interface base de um modelo de pico."""

    name = None
    param_names = ()

    def function(self, t, *params):
        raise NotImplementedError

    def area(self, *params):
        """Área analítica do pico. Retorne None para integrar numericamente."""
        return None

    def initial_guess(self, peak_time, peak_height, dt, **opts):
        raise NotImplementedError

    def bounds(self, guess):
        raise NotImplementedError

    # Restrições usadas no ajuste SIMULTÂNEO (fitting.fit_peaks_cluster), em
    # múltiplos da largura a meia altura (FWHM) medida no sinal:
    #   width_limits = {param: f}      ->  |param| <= f·FWHM
    #   location = (param, antes, depois) -> param em [ápice - antes·FWHM,
    #                                                  ápice + depois·FWHM]
    # Impedem que, numa janela longa, um pico pequeno fique largo e vire
    # "linha de base" ou escorregue para cima do vizinho.
    width_limits = {}
    location = None

    def constrain(self, bounds, apex_time, fwhm):
        """Intersecta `bounds` com as restrições de largura e posição."""
        out = dict(bounds)

        def _set(n, lo, hi):
            lo0, hi0 = out[n]
            lo, hi = max(lo0, lo), min(hi0, hi)
            if hi <= lo:  # restrição incompatível: mantém um intervalo mínimo
                hi = lo + max(abs(lo) * 1e-3, 1e-6)
            out[n] = (lo, hi)

        for n, f in self.width_limits.items():
            _set(n, -f * fwhm, f * fwhm)
        if self.location:
            n, before, after = self.location
            _set(n, apex_time - before * fwhm, apex_time + after * fwhm)
        return out


# ============================================================
#  Gamma  (modelo principal — matemática idêntica à original)
# ============================================================
@register_model("gamma")
class GammaPeak(PeakModel):
    param_names = ("A", "t0", "k", "theta")
    width_limits = {"theta": 1.0}
    location = ("t0", 3.0, 0.0)      # t0 é o início do pico, antes do ápice

    def function(self, t, A, t0, k, theta):
        y = np.zeros_like(t)
        mask = t > t0
        x = t[mask] - t0
        y[mask] = A * (x ** (k - 1)) * np.exp(-x / theta) / (theta ** k * _gamma_fn(k))
        return y

    def area(self, A, t0, k, theta):
        # A curva é A vezes uma PDF Gamma (que integra 1), logo a área é A.
        return A

    def initial_guess(self, peak_time, peak_height, dt, randomize_k=False, **opts):
        k0 = 1.5 + np.random.rand() * 2.0 if randomize_k else 1.5
        return {
            "A": peak_height,
            "t0": peak_time - 0.05,
            "k": k0,
            "theta": dt * 5,
        }

    def bounds(self, guess):
        t0_0 = guess["t0"]
        return {
            "A": (0, np.inf),
            "t0": (t0_0 - 0.5, t0_0 + 0.5),
            "k": (0.1, 10),
            "theta": (0.001, 2),
        }


# ============================================================
#  Gaussiana  (segundo modelo, para demonstrar a pluggabilidade)
# ============================================================
@register_model("gaussian")
class GaussianPeak(PeakModel):
    param_names = ("A", "mu", "sigma")
    width_limits = {"sigma": 1.0}
    location = ("mu", 0.5, 0.5)

    def function(self, t, A, mu, sigma):
        return A * np.exp(-0.5 * ((t - mu) / sigma) ** 2)

    def area(self, A, mu, sigma):
        return A * sigma * np.sqrt(2 * np.pi)

    def initial_guess(self, peak_time, peak_height, dt, **opts):
        return {"A": peak_height, "mu": peak_time, "sigma": dt * 3}

    def bounds(self, guess):
        mu0 = guess["mu"]
        return {
            "A": (0, np.inf),
            "mu": (mu0 - 0.5, mu0 + 0.5),
            "sigma": (1e-4, 2),
        }


# ============================================================
#  EMG — Exponentially Modified Gaussian
#  (Grushka 1972, Anal. Chem. 44:1733; Kalambet et al. 2011)
# ============================================================
@register_model("emg")
class ExpModGaussian(PeakModel):
    """Gaussiana (mu, sigma) convoluída com uma exponencial de decaimento tau.

    Padrão da literatura para picos com cauda. `A` é a área do pico (a curva é
    A vezes uma PDF), como no gamma. Avaliação numericamente estável via
    `erfcx` (evita overflow de exp * erfc quando tau << sigma).
    """

    param_names = ("A", "mu", "sigma", "tau")
    width_limits = {"sigma": 1.0, "tau": 2.0}
    location = ("mu", 1.0, 0.25)     # o ápice fica entre mu e mu + tau

    def function(self, t, A, mu, sigma, tau):
        t = np.asarray(t, dtype=float)
        x = t - mu
        z = (sigma / tau - x / sigma) / np.sqrt(2.0)
        y = np.empty_like(t)

        pos = z >= 0
        # z >= 0: exp(s²/2τ² - x/τ)·erfc(z) = exp(-x²/2s²)·erfcx(z)
        y[pos] = np.exp(-0.5 * (x[pos] / sigma) ** 2) * erfcx(z[pos])
        # z < 0 (cauda, x > s²/τ): o expoente é negativo, forma direta é segura
        neg = ~pos
        y[neg] = np.exp(0.5 * (sigma / tau) ** 2 - x[neg] / tau) * erfc(z[neg])

        return A / (2.0 * tau) * y

    def area(self, A, mu, sigma, tau):
        return A

    def initial_guess(self, peak_time, peak_height, dt, **opts):
        sigma0 = dt * 3
        tau0 = dt * 3
        # Área ≈ altura · largura equivalente de uma gaussiana com variância σ²+τ²
        A0 = peak_height * np.sqrt(2 * np.pi * (sigma0 ** 2 + tau0 ** 2))
        return {"A": A0, "mu": peak_time - tau0 / 2, "sigma": sigma0, "tau": tau0}

    def bounds(self, guess):
        mu0 = guess["mu"]
        return {
            "A": (0, np.inf),
            "mu": (mu0 - 0.5, mu0 + 0.5),
            "sigma": (1e-4, 2),
            "tau": (1e-4, 5),
        }


# ============================================================
#  EGH — Exponential-Gaussian Hybrid
#  (Lan & Jorgenson 2001, J. Chromatogr. A 915:1)
# ============================================================
@register_model("egh")
class ExpGaussHybrid(PeakModel):
    """f(t) = H·exp(-(t-tR)² / (2σ² + τ(t-tR))), e 0 onde o denominador ≤ 0.

    Aproxima a EMG com uma expressão analítica simples. `H` é a altura e `tR`
    o tempo do máximo. τ > 0 dá cauda, τ < 0 dá fronting. Sem área analítica
    exata -> integração numérica.
    """

    param_names = ("H", "tR", "sigma", "tau")
    width_limits = {"sigma": 1.0, "tau": 2.0}
    location = ("tR", 0.5, 0.5)

    def function(self, t, H, tR, sigma, tau):
        t = np.asarray(t, dtype=float)
        x = t - tR
        denom = 2.0 * sigma ** 2 + tau * x
        y = np.zeros_like(t)
        ok = denom > 0
        y[ok] = H * np.exp(-(x[ok] ** 2) / denom[ok])
        return y

    def initial_guess(self, peak_time, peak_height, dt, **opts):
        return {"H": peak_height, "tR": peak_time, "sigma": dt * 3, "tau": dt}

    def bounds(self, guess):
        tR0 = guess["tR"]
        return {
            "H": (0, np.inf),
            "tR": (tR0 - 0.5, tR0 + 0.5),
            "sigma": (1e-4, 2),
            "tau": (-2, 5),
        }
