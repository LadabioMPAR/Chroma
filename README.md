# Chroma

Biblioteca Python para **integração de picos, calibração e quantificação de
cromatogramas de HPLC**, da leitura dos arquivos `.cdf` do equipamento até a
concentração dos analitos.

- Leitura de arquivos netCDF (`.cdf`) do HPLC, com separação por detector
- Correção de linha de base (linear ou BEADS)
- Detecção e ajuste de picos com modelos plugáveis (`gamma`, `gaussian`, `emg`, `egh`)
- Ajuste global com parâmetros de forma (k, θ) compartilhados entre padrões
- Curvas de calibração lineares por analito e quantificação de amostras
- Ferramentas de linha de comando (`chroma-*`) e uma interface gráfica

## Instalação

Requer Python 3.11+.

```bash
git clone https://github.com/LadabioMPAR/Chroma.git
cd Chroma
python -m venv .venv
.venv\Scripts\activate          # Windows  (Linux/macOS: source .venv/bin/activate)
pip install -e .                # ou: pip install -e ".[dev]" para rodar os testes
```

O `requirements.txt` guarda as versões exatas com que o projeto foi testado.

## Uso como biblioteca

```python
from chroma import io, peaks, fitting, calibration

t, y = io.load_chromatogram("amostra.csv")          # CSV com colunas time, signal
idx = peaks.detect_prominence(y, prominence=0.1)
picos = fitting.fit_peaks_individual(t, y, idx, model_name="gamma")

for p in picos:
    print(f"t={p['peak_time']:.2f} min  área={p['area']:.3f}  R²={p['R2']:.4f}")

a, b, r2, n = calibration.fit_linear(areas_padroes, concentracoes)
```

| Módulo | O que faz |
|---|---|
| `chroma.io` | leitura de CDF, leitura/escrita de CSV de cromatograma |
| `chroma.peaks` | detecção de picos (presets `prominence` e `relative_height`) |
| `chroma.baseline` | correção de linha de base (linear e BEADS) |
| `chroma.models` | modelos de pico, num registro plugável |
| `chroma.fitting` | ajuste individual por pico (livre ou com parâmetros travados) |
| `chroma.fitting_global` | ajuste global compartilhando k e θ entre padrões |
| `chroma.analysis` | calibrar (k, θ) nos padrões + analisar amostras travadas |
| `chroma.calibration` | curvas de calibração lineares e sua aplicação |
| `chroma.plotting` | gráficos de cromatograma, ajuste, resíduos, baseline e calibração |
| `chroma.config` | leitura do `config.toml` e resolução de caminhos |

### Adicionando um modelo de pico

```python
from chroma.models import PeakModel, register_model

@register_model("meu_modelo")
class MeuModelo(PeakModel):
    param_names = ("A", "mu", "sigma")
    def function(self, t, A, mu, sigma): ...
    def initial_guess(self, peak_time, peak_height, dt, **opts): ...
    def bounds(self, guess): ...
```

Depois é só usar `model_name="meu_modelo"` (ou `model = "meu_modelo"` no config).

## Ferramentas de linha de comando

Ao instalar, ficam disponíveis comandos independentes: cada um faz uma coisa,
lê e escreve CSVs e é configurado por um bloco do `config.toml`.

| Comando | O que faz | Bloco do config |
|---|---|---|
| `chroma-ler-cdf` | converte `.cdf` em CSV + PNG + resumo de metadados | `[paths]`, `[read_cdf]` |
| `chroma-baseline` | corrige a linha de base (linear ou BEADS) | `[baseline]` |
| `chroma-ajuste` | estima áreas ajustando cada pico (parâmetros livres) | `[individual_fit]` |
| `chroma-analisar` | calibra k/θ nos padrões e analisa amostras com eles travados | `[analysis]` |
| `chroma-calibracao` | monta retas de calibração por analito | `[calibration]` |
| `chroma-quantificar` | aplica as curvas a uma pasta de amostras | `[quantify]` |
| `chroma-gui` | assistente gráfico: CDF → curvas → concentrações | vários |

Todos aceitam `--config <arquivo>`. Sem ele, usam a variável de ambiente
`CHROMA_CONFIG` ou o `config.toml` do diretório atual. **Caminhos relativos do
config são resolvidos a partir da pasta onde ele está**, então um projeto de
análise (config + dados + saídas) funciona de qualquer lugar.

## Exemplo completo

[`examples/padroes_hplc/`](examples/padroes_hplc/) traz 12 cromatogramas de
padrões (glicose, celobiose e xilose em 4 volumes de injeção) e um
[`config.toml`](examples/padroes_hplc/config.toml) pronto:

```bash
chroma-ajuste      --config examples/padroes_hplc/config.toml
chroma-calibracao  --config examples/padroes_hplc/config.toml
chroma-quantificar --config examples/padroes_hplc/config.toml
```

```
  [Glicose]    conc = 0.24114·área + 0   R²=0.9995  (n=4)
  [Celobiose]  conc = 0.23828·área + 0   R²=0.9991  (n=4)
  [Xilose]     conc = 0.25082·área + 0   R²=0.9999  (n=4)
```

Como as "amostras" são os próprios padrões, as concentrações calculadas
reproduzem os valores nominais (p.ex. glicose 1,46 / 2,97 / 6,03 g/L para
1,5 / 3 / 6 g/L), um bom teste de sanidade. As saídas vão para
`examples/padroes_hplc/saidas/` (não versionada).

## Estrutura do repositório

```
src/chroma/        a biblioteca
  cli/               ferramentas de linha de comando (chroma-*)
tests/             testes (pytest)
examples/          projeto de exemplo autocontido (config + dados)
analises/          análises do laboratório: config.toml, dados, resultados e
                   scripts/saídas antigas (archive/). Não faz parte do pacote.
tools/exporter/    monitor que envia as corridas do HPLC ao Google Drive
pyproject.toml     metadados do pacote, dependências e comandos
```

Para rodar as análises do laboratório:

```bash
chroma-ajuste --config analises/config.toml
```

## Testes

```bash
pip install -e ".[dev]"
pytest
```

## Monitor do HPLC

`tools/exporter/monitor_hplc.py` é uma ferramenta à parte (não faz parte do
pacote) e precisa de `watchdog`, `google-api-python-client` e `google-auth`.
O arquivo de credenciais **não é versionado** (está no `.gitignore`).

## Licença

GPL-3.0. Veja [LICENSE](LICENSE).
