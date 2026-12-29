"""
Extractor: Brazilian ANP Biodiesel Prices (Weekly, region columns)

Source: ANP - Preços Médios Ponderados Semanais (2013-)
URL: https://www.gov.br/anp/pt-br/assuntos/precos-e-defesa-da-concorrencia/precos/ppidp/precos-medios-ponderados-semanais-2013.xls

Output:
  1) datasets/BR_BIODIESEL_PRICES_WEEKLY.csv
     - Columns: Date, Biodiesel_North, Biodiesel_Northeast, Biodiesel_MidWest, Biodiesel_Southeast, Biodiesel_South
  2) datasets/BR_DIESEL_PRICES_WEEKLY.csv
     - Columns: Date, Biodiesel_{Region}, DieselS10_{Region} (outer join on Date)

Notes:
- The input XLS structure can change. This extractor attempts to infer column names robustly.
- It reads all sheets, concatenates, filters rows for Biodiesel and Diesel S-10, normalizes region names, then pivots to one column per region.
"""

import io
import logging
import ssl
from pathlib import Path
from typing import Dict, List, Optional

import pandas as pd
import requests as rq
import urllib3

# Ensure utils are importable regardless of run context
import os
import sys
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from import_utils import save_dataset  # noqa: E402

# Offline compatibility
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from offline_io import track_run, record_series  # noqa: E402
OFFLINE_ENABLED = True


# Logging
logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')
logger = logging.getLogger(__name__)

# Silence SSL warnings for ANP site
urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)


class TLSAdapter(rq.adapters.HTTPAdapter):
    """Custom HTTPS adapter with relaxed SSL to handle legacy servers."""

    def init_poolmanager(self, *args, **kwargs):
        ctx = urllib3.util.ssl_.create_urllib3_context()
        ctx.check_hostname=True
        ctx.verify_mode = ssl.CERT_REQUIRED
        kwargs['ssl_context'] = ctx
        return super(TLSAdapter, self).init_poolmanager(*args, **kwargs)


class BrazilANPBiodieselPricesExtractor:
    def __init__(self):
        self.url = (
            "https://www.gov.br/anp/pt-br/assuntos/precos-e-defesa-da-concorrencia/precos/ppidp/"
            "precos-medios-ponderados-semanais-2013.xls"
        )
        self.output_filename = "BR_BIODIESEL_PRICES_WEEKLY.csv"
        self.combined_output_filename = "BR_DIESEL_PRICES_WEEKLY.csv"

        # Portuguese to English region normalization
        self.region_map = {
            'NORTE': 'North',
            'NORDESTE': 'Northeast',
            'CENTRO-OESTE': 'MidWest',
            'CENTRO OESTE': 'MidWest',
            'CO': 'MidWest',
            'SUDESTE': 'Southeast',
            'SUL': 'South',
            'N': 'North',
            'NE': 'Northeast',
            'SE': 'Southeast',
            'S': 'South',
            'BRASIL': 'Brazil',
        }

        # Product name variants to target
        self.product_aliases = {
            'biodiesel', 'bio diesel', 'b100', 'b-100'
        }

    def _create_session(self) -> rq.Session:
        s = rq.Session()
        s.mount('https://', TLSAdapter())
        return s

    def _download_xls(self) -> bytes:
        logger.info("Downloading ANP weekly weighted prices XLS...")
        session = self._create_session()
        resp = session.get(self.url, timeout=60, verify=True)
        resp.raise_for_status()
        return resp.content

    def _promote_header(self, df: pd.DataFrame) -> pd.DataFrame:
        """Detect ANP two-row header (Produto / Região names) and build columns explicitly."""
        if df.empty:
            return df
        def norm(v):
            return '' if v is None else str(v).strip()
        header_row = None
        max_scan = min(200, len(df))
        for i in range(max_scan):
            first_cell = norm(df.iloc[i, 0])
            if first_cell.lower() == 'produto':
                header_row = i
                break
        if header_row is None or header_row + 1 >= len(df):
            return df
        # Build columns from two-row header, keep only non-empty region names
        # Region names live on h2 (second header row), but "Brasil" sits on h1 (first row)
        m = df.shape[1]
        h1 = df.iloc[header_row].tolist()
        h2 = df.iloc[header_row + 1].tolist()
        def col_name(i):
            """Return a column name from the two-row header, checking both rows."""
            for row in (h2, h1):
                val = norm(row[i]) if i < len(row) else ''
                low = val.lower()
                if low not in ('', 'nan', 'região', 'regiao', 'produto', 'período', 'periodo'):
                    return val
            return ''
        keep_indices = [0, 1, 2]
        region_names = []
        for i in range(3, m):
            rn = col_name(i)
            if rn:
                keep_indices.append(i)
                region_names.append(rn)
        columns = ['Produto', 'PeriodoInicio', 'PeriodoFim'] + region_names
        logger.info(f"Header detected at row {header_row}. m={m}, keep_indices={keep_indices}, columns={columns}")
        body = df.iloc[header_row + 2 :, keep_indices].copy()
        logger.info(f"Body shape before set columns: {body.shape}")
        body.columns = columns
        # Remove potential repeated headers in body
        body = body[body['Produto'].str.lower() != 'produto']
        # Drop rows fully empty in regions
        body = body.dropna(how='all')
        return body

    @staticmethod
    def _find_column(df: pd.DataFrame, candidates: List[str]) -> Optional[str]:
        cols = {c.strip(): c for c in df.columns if isinstance(c, str)}
        lowered = {c.lower(): orig for c, orig in cols.items()}
        for cand in candidates:
            if cand in df.columns:
                return cand
        for cand in candidates:
            lc = cand.lower()
            if lc in lowered:
                return lowered[lc]
        # fuzzy contains
        for cand in candidates:
            lc = cand.lower()
            for k, orig in lowered.items():
                if lc in k:
                    return orig
        return None

    def _normalize_regions(self, s: pd.Series) -> pd.Series:
        def norm(x):
            if not isinstance(x, str):
                return x
            v = x.strip().upper()
            return self.region_map.get(v, x.title())
        return s.map(norm)

    def _is_biodiesel_row(self, val) -> bool:
        if not isinstance(val, str):
            return False
        txt = val.strip().lower()
        if txt in self.product_aliases:
            return True
        return 'biodiesel' in txt or 'b-100' in txt or 'b100' in txt

    def _is_diesel_s10_row(self, val) -> bool:
        if not isinstance(val, str):
            return False
        txt = val.strip().lower()
        normalized = txt.replace('-', '').replace(' ', '')
        return 'diesel' in txt and 's10' in normalized and 'bio' not in txt

    @staticmethod
    def _to_numeric_locale(series: pd.Series) -> pd.Series:
        def convert(x):
            if x is None:
                return pd.NA
            s = str(x).strip()
            if s == '' or s.upper() == 'NAN' or s == '***':
                return pd.NA
            # If both separators exist, assume dot as thousands and comma as decimal
            if ',' in s and '.' in s:
                s = s.replace('.', '')
                s = s.replace(',', '.')
                return s
            # If only comma present, treat as decimal comma
            if ',' in s and '.' not in s:
                s = s.replace(',', '.')
                return s
            # Only dot or pure digits -> leave as is
            return s
        return pd.to_numeric(series.map(convert), errors='coerce')

    def _read_all_sheets(self, content: bytes) -> List[pd.DataFrame]:
        with io.BytesIO(content) as bio:
            xls = pd.ExcelFile(bio)
            frames: List[pd.DataFrame] = []
            for sheet in xls.sheet_names:
                try:
                    df = xls.parse(sheet, header=None, dtype=str)
                    # drop all-empty columns and rows
                    df = df.dropna(how='all')
                    df = df.dropna(axis=1, how='all')
                    if not df.empty:
                        logger.info(f"Loaded sheet: {sheet} | shape={df.shape}")
                        frames.append(df)
                except Exception as e:
                    logger.warning(f"Failed reading sheet '{sheet}': {e}")
            return frames

    def _extract_product(self, df: pd.DataFrame, match_fn) -> Optional[pd.DataFrame]:
        """Extract price data for rows where match_fn(product_name) is True."""
        df = self._promote_header(df)
        if 'Produto' not in df.columns:
            return None
        work = df.copy()
        work = work[work['Produto'].astype(str).apply(match_fn)]

        if work.empty:
            return None

        region_cols = [c for c in work.columns if c not in ['Produto', 'PeriodoInicio', 'PeriodoFim']]
        work[region_cols] = work[region_cols].replace('***', pd.NA)
        for c in region_cols:
            work[c] = self._to_numeric_locale(work[c])
        work['Date'] = pd.to_datetime(work['PeriodoFim'], errors='coerce')
        tall = work.melt(id_vars=['Date'], value_vars=region_cols, var_name='Region', value_name='Price')
        tall = tall.dropna(subset=['Date'])
        tall['Region'] = self._normalize_regions(tall['Region'])
        tall = tall.groupby(['Date', 'Region'], as_index=False)['Price'].mean()
        return tall

    def _pivot_regions(self, df: pd.DataFrame, prefix: str = 'Biodiesel') -> pd.DataFrame:
        wide = df.pivot(index='Date', columns='Region', values='Price').sort_index()
        wide = wide.rename(columns={c: f"{prefix}_{c}" for c in wide.columns})
        wide = wide.reset_index()
        desired = [
            f'{prefix}_Brazil',
            f'{prefix}_North', f'{prefix}_Northeast', f'{prefix}_MidWest',
            f'{prefix}_Southeast', f'{prefix}_South'
        ]
        cols = ['Date'] + [c for c in desired if c in wide.columns] + [
            c for c in wide.columns if c not in ['Date'] + desired
        ]
        return wide[cols]

    def _collect_product(self, frames: List[pd.DataFrame], match_fn, label: str) -> Optional[pd.DataFrame]:
        """Extract and concatenate a product from all sheets into a tall DataFrame."""
        extracted: List[pd.DataFrame] = []
        for f in frames:
            part = self._extract_product(f, match_fn)
            if part is not None and not part.empty:
                extracted.append(part)
        if not extracted:
            logger.warning(f"No {label} data found in provided XLS.")
            return None
        tall = pd.concat(extracted, ignore_index=True)
        tall = tall.dropna(subset=['Date'])
        tall = tall.sort_values('Date')
        tall = tall.drop_duplicates(['Date', 'Region'], keep='last')
        return tall

    def extract(self) -> Optional[pd.DataFrame]:
        try:
            content = self._download_xls()
            frames = self._read_all_sheets(content)
            # Debug: peek first rows of the first sheet to infer structure
            if frames:
                df0 = frames[0]
                sample_rows = min(30, len(df0))
                for i in range(sample_rows):
                    row_vals = [str(v) for v in df0.iloc[i].tolist()[:8]]
                    logger.info(f"ROW {i}: {row_vals}")
            # Quick debug: log product options per sheet to tune filters if needed
            for df in frames:
                product_col = self._find_column(df, [
                    'Produto', 'Produto_Produto', 'Combustível', 'Produto/Serviço', 'Produto Especificação', 'Produto Descrição'
                ])
                if product_col:
                    try:
                        prod_sample = (
                            pd.Series(df[product_col].astype(str).str.strip())
                            .str.normalize('NFKD')
                            .str.encode('ascii', errors='ignore')
                            .str.decode('ascii')
                            .str.upper()
                            .unique()[:15]
                        )
                        logger.info(f"Detected product column '{product_col}', examples: {list(prod_sample)}")
                    except Exception:
                        pass
                else:
                    logger.info(f"Could not detect product column. Available columns: {list(df.columns)}")

            # Extract biodiesel
            biodiesel_tall = self._collect_product(frames, self._is_biodiesel_row, 'biodiesel')
            if biodiesel_tall is None:
                logger.error("No biodiesel data found in provided XLS.")
                return None

            biodiesel_wide = self._pivot_regions(biodiesel_tall, prefix='Biodiesel')
            save_dataset(biodiesel_wide, self.output_filename, index=False)
            logger.info(
                f"Saved biodiesel weekly regional prices to {self.output_filename} with shape {biodiesel_wide.shape}"
            )

            # Bloomberg-shape sidecars (replace BRPPBDTO/BRPPBDSO/BRPPBDCO Index pulls).
            # Bloomberg dated each weekly print on the Monday of the reporting week;
            # ANP dates the Sunday at week-end. Shift back to Monday so the sidecar
            # is a drop-in replacement.
            bd_legacy = biodiesel_wide.copy()
            bd_legacy['DATE'] = (
                pd.to_datetime(bd_legacy['Date']) - pd.to_timedelta(6, unit='D')
            ).dt.strftime('%Y-%m-%d')
            for src_col, legacy_col, fname in [
                ('Biodiesel_Brazil',  'BR_BIODIESEL_PRICE',          'BR_BIODIESEL_PRICE.csv'),
                ('Biodiesel_South',   'BR_BIODIESEL_PRICE_SOUTH',    'BR_BIODIESEL_PRICE_SOUTH.csv'),
                ('Biodiesel_MidWest', 'BR_BIODIESEL_PRICE_MID_WEST', 'BR_BIODIESEL_PRICE_MID_WEST.csv'),
            ]:
                if src_col in bd_legacy.columns:
                    legacy = bd_legacy[['DATE', src_col]].dropna(subset=[src_col]).rename(
                        columns={src_col: legacy_col}
                    )
                    save_dataset(legacy, fname, index=False)
                    logger.info(f"Saved {fname} ({len(legacy)} rows)")

            # Extract diesel S-10
            diesel_s10_wide = None
            diesel_s10_tall = self._collect_product(frames, self._is_diesel_s10_row, 'diesel S-10')
            if diesel_s10_tall is not None:
                diesel_s10_wide = self._pivot_regions(diesel_s10_tall, prefix='DieselS10')
                save_dataset(diesel_s10_wide, self.combined_output_filename, index=False)
                logger.info(
                    f"Saved diesel S-10 prices to {self.combined_output_filename} with shape {diesel_s10_wide.shape}"
                )
            else:
                logger.warning("Diesel S-10 data not found; CSV not generated.")

            return {"biodiesel_wide": biodiesel_wide, "diesel_s10_wide": diesel_s10_wide}
        except Exception as e:
            logger.error(f"Failed to extract biodiesel prices: {e}")
            return None


def _biodiesel_to_long(wide: pd.DataFrame) -> pd.DataFrame:
    """Wide biodiesel regional columns -> long (date, value, dims.region)."""
    value_cols = [c for c in wide.columns if c.startswith("Biodiesel_")]
    long = wide.melt(id_vars=["Date"], value_vars=value_cols,
                     var_name="region_col", value_name="value").dropna(subset=["value"])
    long["region"] = long["region_col"].str.replace("Biodiesel_", "", regex=False)
    long["dims"] = long["region"].map(lambda r: {"region": str(r)})
    long = long.rename(columns={"Date": "date"})[["date", "value", "dims"]]
    long["date"] = pd.to_datetime(long["date"]).dt.date
    return long


def _combined_to_long(wide: pd.DataFrame) -> pd.DataFrame:
    """Wide DieselS10_{Region} -> long (date, value, dims.region). Preserves `Brazil` as a region."""
    value_cols = [c for c in wide.columns if c.startswith("DieselS10_")]
    long = wide.melt(id_vars=["Date"], value_vars=value_cols,
                     var_name="col", value_name="value").dropna(subset=["value"])
    long["region"] = long["col"].str.replace("DieselS10_", "", regex=False)
    long["dims"] = long["region"].map(lambda r: {"region": str(r)})
    long = long.rename(columns={"Date": "date"})[["date", "value", "dims"]]
    long["date"] = pd.to_datetime(long["date"]).dt.date
    return long


def run():
    """Entry point with Offline compatibility wrapper."""
    with track_run("br_biodiesel_prices_anp") as stats:
        extractor = BrazilANPBiodieselPricesExtractor()
        result = extractor.extract()
        if not result:
            return None

        bio_wide = result.get("biodiesel_wide")
        diesel_wide = result.get("diesel_s10_wide")

        if bio_wide is not None and not bio_wide.empty:
            long_bio = _biodiesel_to_long(bio_wide)
            r = record_series(long_bio, series_id="BR_BIODIESEL_PRICES_WEEKLY", run_id=stats["run_id"])
            stats["rows_written"] += r.rows_written
            stats["rows_added"]   += r.rows_added
            stats["rows_revised"] += r.rows_revised
            logger.info(f"BR_BIODIESEL_PRICES_WEEKLY compatibility hook: processed {r.rows_written}")

        if diesel_wide is not None and not diesel_wide.empty:
            long_all = _combined_to_long(diesel_wide)
            r = record_series(long_all, series_id="BR_DIESEL_PRICES_WEEKLY", run_id=stats["run_id"])
            stats["rows_written"] += r.rows_written
            stats["rows_added"]   += r.rows_added
            stats["rows_revised"] += r.rows_revised
            logger.info(f"BR_DIESEL_PRICES_WEEKLY compatibility hook: processed {r.rows_written}")


def main():
    """Backwards-compatible alias for run()."""
    return run()


if __name__ == "__main__":
    run()


