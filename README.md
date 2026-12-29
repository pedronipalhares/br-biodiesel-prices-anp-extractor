# Brazil · Biodiesel prices ANP

Track regional biodiesel prices and changes in the cost of blending diesel. Compare equivalent delivery periods and regions.

**Energy and biofuels** · Python 3.11 · [Portfolio index](https://github.com/pedronipalhares/br-slaughter-ibge-extractor/tree/portfolio)

> **Download verified** · The live run produced 5 local file(s) and passed the runner’s output checks. This confirms retrieval at test time. It does not establish that every historical period is complete.

## Data and method

**Source** — `www.gov.br`

1. [br_biodiesel_prices_anp](extractors/br_biodiesel_prices_anp.py) → `BR_BIODIESEL_PRICE.csv`, `BR_BIODIESEL_PRICES_WEEKLY.csv`, `BR_BIODIESEL_PRICE_MID_WEST.csv` and additional files.

**Implementation guide** — [`_download_xls()`](extractors/br_biodiesel_prices_anp.py#L94) · [`_normalize_regions()`](extractors/br_biodiesel_prices_anp.py#L166) · [`_read_all_sheets()`](extractors/br_biodiesel_prices_anp.py#L210) · [`_extract_product()`](extractors/br_biodiesel_prices_anp.py#L227) · [`_collect_product()`](extractors/br_biodiesel_prices_anp.py#L263) · [`extract()`](extractors/br_biodiesel_prices_anp.py#L279) · [`run()`](extractors/br_biodiesel_prices_anp.py#L385)

## Installation

Use an isolated environment. The commands below use macOS or Linux.

```sh
git clone https://github.com/pedronipalhares/br-biodiesel-prices-anp-extractor.git
cd br-biodiesel-prices-anp-extractor
python3.11 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
```

## Access and configuration

The code does not require an API key. Access remains subject to the source provider’s terms and availability.

## Run and verify

```sh
python -m unittest -v
python run.py --check
python run.py
```

The tests load the source modules with outbound connections disabled and check local file writes, empty results, path containment and log redaction. The second command prints the [execution plan](source.json) without downloading data. The final command runs the pipeline.

## Outputs

Look under `datasets/`. The runner checks for populated files and reports how many were written during this run. A prior file can remain available when the source has no update. Check observation dates before using it.

| File or pattern | Fields and units |
| --- | --- |
| `BR_BIODIESEL_PRICE.csv` | `DATE`, `BR_BIODIESEL_PRICE` |
| `BR_BIODIESEL_PRICES_WEEKLY.csv` | `Date`, `Biodiesel_Brazil`, `Biodiesel_North`, `Biodiesel_Northeast`, `Biodiesel_MidWest`, `Biodiesel_Southeast`, `Biodiesel_South` |
| `BR_BIODIESEL_PRICE_MID_WEST.csv` | `DATE`, `BR_BIODIESEL_PRICE_MID_WEST` |
| `BR_BIODIESEL_PRICE_SOUTH.csv` | `DATE`, `BR_BIODIESEL_PRICE_SOUTH` |
| `BR_DIESEL_PRICES_WEEKLY.csv` | `Date`, `DieselS10_Brazil`, `DieselS10_North`, `DieselS10_Northeast`, `DieselS10_MidWest`, `DieselS10_Southeast`, `DieselS10_South` |

## Inspect a result

Run this from the repository root after a successful refresh.

```python
from pathlib import Path

import pandas as pd

files = sorted(Path("datasets").glob("BR_BIODIESEL_PRICE.csv"))
if not files:
    raise FileNotFoundError("Check the download summary and available products.")
frame = pd.read_csv(files[0], low_memory=False)
print(files[0].name, frame.shape)
print(frame.columns.tolist())
print(frame.tail(5).to_string(index=False))
```

## Troubleshooting and reproducibility

- **Access error** — Check the provider’s availability and your access rights. For HTTP 429, wait before retrying. Keep certificate verification enabled.
- **Empty or changed output** — Compare the source release with the expected fields above. Review the parser before filling gaps or treating missing values as zero.
- **Revision history** — Archive dated copies outside Git and record the retrieval date and source release. Re-running the same query can revise prior periods.

The repository tracks code and declared reference files. Credentials, local inputs, downloaded data, logs and virtual environments stay out of Git. Review the original provider’s terms before sharing derived data.
