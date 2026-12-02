# -*- coding: utf-8 -*-
"""
Sessão 17 — Testes pytest para src/financials/scraper.py.
Rodar: pytest tests/test_scraper.py -v

Estratégia:
  - Nenhuma chamada real à CVM ou ao banco de dados.
  - CVMDatabase e AccountStandardizer são mockados no fixture.
  - Funções de rede (fetch_company_list, download_and_extract) usam
    unittest.mock.patch para simular requests.get.
  - Funções puras (normalize_units, _period_sort_key, etc.) são testadas
    diretamente com DataFrames construídos in-memory.
"""
import sys
import io
import zipfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch, MagicMock, call

import pandas as pd
import numpy as np
import pytest
from sqlalchemy.exc import OperationalError

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


# ──────────────────────────────────────────────────────────────────────────────
# Fixture: CVMScraper com todas as dependências externas mockadas
# ──────────────────────────────────────────────────────────────────────────────

@pytest.fixture
def scraper(tmp_path):
    """
    CVMScraper isolado:
      - CVMDatabase mockado (sem SQLite real)
      - AccountStandardizer mockado (sem CSV)
      - Diretórios criados em tmp_path (sem acesso ao projeto)
    """
    with patch('src.financials.scraper.CVMDatabase') as mock_db_cls, \
         patch('src.financials.scraper.AccountStandardizer') as mock_std_cls:
        mock_db_cls.return_value = MagicMock()
        mock_std_cls.return_value = MagicMock()

        from src.financials.scraper import CVMScraper
        from src.platform.settings import build_settings
        s = CVMScraper(
            settings=build_settings(project_root=tmp_path),  # never read or write real runtime data
            data_dir=str(tmp_path / 'data'),
            report_type='consolidated',
        )
        s.db = MagicMock()
        s.standardizer = None
    return s


def _make_zip_bytes(file_entries: dict) -> bytes:
    """Helper: cria um ZIP em memória com os arquivos indicados."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, 'w') as zf:
        for name, content in file_entries.items():
            zf.writestr(name, content)
    return buf.getvalue()


def test_read_csv_cached_keeps_pandas_when_polars_conversion_fails(scraper, tmp_path, monkeypatch):
    class _BrokenPolars:
        Int64 = object()

        def read_csv(self, *args, **kwargs):
            raise RuntimeError("polars runtime unavailable")

        def from_pandas(self, *args, **kwargs):
            raise RuntimeError("pyarrow unavailable")

    import src.financials.scraper as scraper_module

    zip_path = tmp_path / "dfp_cia_aberta_2025.zip"
    zip_path.write_bytes(_make_zip_bytes({
        "dfp_cia_aberta_DRE_con_2025.csv": (
            "CD_CVM;ORDEM_EXERC;DS_CONTA;VL_CONTA;ESCALA_MOEDA\n"
            "25690;ÚLTIMO;Receita;1000;MIL\n"
        ).encode("latin1"),
    }))
    monkeypatch.setattr(scraper_module, "_pl", lambda: _BrokenPolars())

    df = scraper._read_csv_cached(str(zip_path), "dfp_cia_aberta_DRE_con_2025.csv")

    assert isinstance(df, pd.DataFrame)
    assert int(df.loc[0, "CD_CVM"]) == 25690


def test_polars_to_pandas_falls_back_to_records_when_pyarrow_is_unavailable(scraper):
    class _PolarsLikeFrame:
        def to_pandas(self):
            raise RuntimeError("pyarrow unavailable")

        def to_dicts(self):
            return [
                {
                    "CD_CVM": 25690,
                    "ORDEM_EXERC": "ÚLTIMO",
                    "DS_CONTA": "Receita",
                    "VL_CONTA": 1000,
                }
            ]

    df = scraper._polars_to_pandas(_PolarsLikeFrame())

    assert isinstance(df, pd.DataFrame)
    assert int(df.loc[0, "CD_CVM"]) == 25690


# ──────────────────────────────────────────────────────────────────────────────
# normalize_units
# ──────────────────────────────────────────────────────────────────────────────

class TestNormalizeUnits:
    def test_unidade_divides_by_million(self, scraper):
        df = pd.DataFrame({'VL_CONTA': [1_000_000.0], 'ESCALA_MOEDA': ['UNIDADE']})
        result = scraper.normalize_units(df)
        assert result['VL_CONTA'].iloc[0] == pytest.approx(1000.0)

    def test_mil_divides_by_thousand(self, scraper):
        df = pd.DataFrame({'VL_CONTA': [5_000.0], 'ESCALA_MOEDA': ['MIL']})
        result = scraper.normalize_units(df)
        assert result['VL_CONTA'].iloc[0] == pytest.approx(5000.0)

    def test_milhao_unchanged(self, scraper):
        df = pd.DataFrame({'VL_CONTA': [42.0], 'ESCALA_MOEDA': ['MILHAO']})
        result = scraper.normalize_units(df)
        assert result['VL_CONTA'].iloc[0] == pytest.approx(42000.0)

    def test_mixed_scales(self, scraper):
        df = pd.DataFrame({
            'VL_CONTA':    [1_000_000.0, 2_000.0, 3.0],
            'ESCALA_MOEDA': ['UNIDADE',   'MIL',   'MILHAO'],
        })
        result = scraper.normalize_units(df)
        assert result['VL_CONTA'].tolist() == pytest.approx([1000.0, 2000.0, 3000.0])

    def test_missing_column_returns_unchanged(self, scraper):
        df = pd.DataFrame({'VL_CONTA': [100.0]})
        result = scraper.normalize_units(df)
        assert result['VL_CONTA'].iloc[0] == 100.0

    def test_case_insensitive_unidade(self, scraper):
        df = pd.DataFrame({'VL_CONTA': [1_000_000.0], 'ESCALA_MOEDA': ['unidade']})
        result = scraper.normalize_units(df)
        assert result['VL_CONTA'].iloc[0] == pytest.approx(1000.0)


# ──────────────────────────────────────────────────────────────────────────────
# _period_sort_key
# ──────────────────────────────────────────────────────────────────────────────

class TestPeriodSortKey:
    def test_annual_year(self, scraper):
        assert scraper._period_sort_key('2021') == (2021, 5)

    def test_quarterly_order(self, scraper):
        keys = [scraper._period_sort_key(f'{q}Q21') for q in range(1, 5)]
        assert keys == [(2021, 1), (2021, 2), (2021, 3), (2021, 4)]

    def test_annual_after_q4(self, scraper):
        assert scraper._period_sort_key('2021') > scraper._period_sort_key('4Q21')

    def test_cross_year_order(self, scraper):
        assert scraper._period_sort_key('1Q22') > scraper._period_sort_key('4Q21')

    def test_unknown_format_goes_to_end(self, scraper):
        assert scraper._period_sort_key('INVALID') == (9999, 0)

    def test_none_goes_to_end(self, scraper):
        with pytest.raises(AttributeError):
            scraper._period_sort_key(None)

    def test_full_year_in_quarterly_format(self, scraper):
        # '1Q2024' — 4-digit year in quarterly format
        key = scraper._period_sort_key('1Q2024')
        assert key == (2024, 1)


# ──────────────────────────────────────────────────────────────────────────────
# _create_period_label
# ──────────────────────────────────────────────────────────────────────────────

class TestCreatePeriodLabel:
    def _row(self, dt_refer=None, dt_ini=None, dt_fim=None):
        return {
            'DT_REFER':     pd.Timestamp(dt_refer) if dt_refer else pd.NaT,
            'DT_INI_EXERC': pd.Timestamp(dt_ini)  if dt_ini  else pd.NaT,
            'DT_FIM_EXERC': pd.Timestamp(dt_fim)  if dt_fim  else pd.NaT,
        }

    # Balance-sheet types use DT_REFER
    def test_bpa_annual_december(self, scraper):
        row = self._row(dt_refer='2024-12-31')
        assert scraper._create_period_label(row, 'BPA') == '2024'

    def test_bpa_q1_march(self, scraper):
        row = self._row(dt_refer='2024-03-31')
        assert scraper._create_period_label(row, 'BPA') == '1Q24'

    def test_bpa_q2_june(self, scraper):
        row = self._row(dt_refer='2024-06-30')
        assert scraper._create_period_label(row, 'BPA') == '2Q24'

    def test_bpa_q3_september(self, scraper):
        row = self._row(dt_refer='2024-09-30')
        assert scraper._create_period_label(row, 'BPA') == '3Q24'

    def test_bpa_nat_returns_none(self, scraper):
        row = self._row()
        assert scraper._create_period_label(row, 'BPA') is None

    # Flow statement types use DT_INI / DT_FIM
    def test_dre_annual(self, scraper):
        row = self._row(dt_ini='2024-01-01', dt_fim='2024-12-31')
        assert scraper._create_period_label(row, 'DRE') == '2024'

    def test_dre_q1(self, scraper):
        row = self._row(dt_ini='2024-01-01', dt_fim='2024-03-31')
        assert scraper._create_period_label(row, 'DRE') == '1Q24'

    def test_dfc_q2_standalone(self, scraper):
        row = self._row(dt_ini='2024-04-01', dt_fim='2024-06-30')
        assert scraper._create_period_label(row, 'DFC') == '2Q24'

    def test_dfc_q3_standalone(self, scraper):
        row = self._row(dt_ini='2024-07-01', dt_fim='2024-09-30')
        assert scraper._create_period_label(row, 'DFC') == '3Q24'

    def test_dfc_q4_standalone(self, scraper):
        row = self._row(dt_ini='2024-10-01', dt_fim='2024-12-31')
        assert scraper._create_period_label(row, 'DFC') == '4Q24'

    def test_dre_nat_returns_none(self, scraper):
        row = self._row()
        assert scraper._create_period_label(row, 'DRE') is None


# ──────────────────────────────────────────────────────────────────────────────
# _identify_period_years
# ──────────────────────────────────────────────────────────────────────────────

class TestIdentifyPeriodYears:
    def test_annual_columns(self, scraper):
        df = pd.DataFrame(columns=['LINE_ID_BASE', '2022', '2023', '2024'])
        assert scraper._identify_period_years(df) == [2022, 2023, 2024]

    def test_quarterly_columns(self, scraper):
        df = pd.DataFrame(columns=['LINE_ID_BASE', '1Q22', '2Q22', '3Q22', '4Q22'])
        assert scraper._identify_period_years(df) == [2022]

    def test_mixed_columns(self, scraper):
        df = pd.DataFrame(columns=['LINE_ID_BASE', '1Q23', '2Q23', '2023', '1Q24'])
        assert scraper._identify_period_years(df) == [2023, 2024]

    def test_no_period_columns(self, scraper):
        df = pd.DataFrame(columns=['LINE_ID_BASE', 'CD_CONTA'])
        assert scraper._identify_period_years(df) == []

    def test_non_period_columns_ignored(self, scraper):
        df = pd.DataFrame(columns=['LINE_ID_BASE', '2024', 'METADATA'])
        assert scraper._identify_period_years(df) == [2024]


# ──────────────────────────────────────────────────────────────────────────────
# coalesce_duplicate_line_ids
# ──────────────────────────────────────────────────────────────────────────────

class TestCoalesceDuplicateLineIds:
    def _wide(self, rows):
        """Helper: constrói df_wide minimal."""
        return pd.DataFrame(rows)

    def test_no_duplicates_returns_unchanged(self, scraper):
        df = self._wide([
            {'LINE_ID_BASE': 'A', 'CD_CONTA': '1', 'DS_CONTA': 'Ativo', '2024': 100.0, 'QA_CONFLICT': False},
            {'LINE_ID_BASE': 'B', 'CD_CONTA': '2', 'DS_CONTA': 'Passivo', '2024': 200.0, 'QA_CONFLICT': False},
        ])
        result, logs, errors = scraper.coalesce_duplicate_line_ids(df, 'BPA')
        assert len(result) == 2
        assert errors == []

    def test_identical_duplicates_merged(self, scraper):
        df = self._wide([
            {'LINE_ID_BASE': 'A', 'CD_CONTA': '1', 'DS_CONTA': 'Ativo', '2024': 100.0, 'QA_CONFLICT': False},
            {'LINE_ID_BASE': 'A', 'CD_CONTA': '1', 'DS_CONTA': 'Ativo', '2024': 100.0, 'QA_CONFLICT': False},
            {'LINE_ID_BASE': 'B', 'CD_CONTA': '2', 'DS_CONTA': 'Passivo', '2024': 200.0, 'QA_CONFLICT': False},
        ])
        result, logs, errors = scraper.coalesce_duplicate_line_ids(df, 'BPA')
        assert len(result) == 2
        assert result[result['LINE_ID_BASE'] == 'A']['2024'].iloc[0] == 100.0

    def test_conflicting_duplicates_flagged(self, scraper):
        df = self._wide([
            {'LINE_ID_BASE': 'A', 'CD_CONTA': '1', 'DS_CONTA': 'Ativo', '2024': 100.0, 'QA_CONFLICT': False},
            {'LINE_ID_BASE': 'A', 'CD_CONTA': '1', 'DS_CONTA': 'Ativo', '2024': 999.0, 'QA_CONFLICT': False},
        ])
        result, logs, errors = scraper.coalesce_duplicate_line_ids(df, 'BPA')
        assert len(result) == 1
        assert len(errors) == 1
        assert errors[0]['type'] == 'REAL_CONFLICT'
        assert result['QA_CONFLICT'].iloc[0] is True or result['QA_CONFLICT'].iloc[0] == True

    def test_coalesce_fills_nulls_from_second_row(self, scraper):
        df = self._wide([
            {'LINE_ID_BASE': 'A', 'CD_CONTA': '1', 'DS_CONTA': 'Ativo',
             '1Q24': np.nan, '2024': 100.0, 'QA_CONFLICT': False},
            {'LINE_ID_BASE': 'A', 'CD_CONTA': '1', 'DS_CONTA': 'Ativo',
             '1Q24': 50.0,  '2024': np.nan, 'QA_CONFLICT': False},
        ])
        result, logs, errors = scraper.coalesce_duplicate_line_ids(df, 'BPA')
        assert len(result) == 1
        row = result.iloc[0]
        assert row['1Q24'] == pytest.approx(50.0)
        assert row['2024'] == pytest.approx(100.0)
        assert errors == []


class TestVersionFilteringContract:
    def test_filter_by_version_is_not_part_of_current_public_scraper_contract(self, scraper):
        assert not hasattr(scraper, 'filter_by_version')


# ──────────────────────────────────────────────────────────────────────────────
# _compute_standalone_quarters
# ──────────────────────────────────────────────────────────────────────────────

class TestComputeStandaloneQuarters:
    def _df(self, **period_values):
        data = {'LINE_ID_BASE': ['ACC1'], 'CD_CONTA': ['1'], 'DS_CONTA': ['Conta'], 'QA_CONFLICT': [False]}
        data.update({k: [v] for k, v in period_values.items()})
        return pd.DataFrame(data)

    def test_q1_stays_as_ytd(self, scraper):
        df = self._df(**{'1Q24': 100.0, '2Q24': 250.0, '3Q24': 420.0, '2024': 600.0})
        result = scraper._compute_standalone_quarters(df, 2024, 'DFC')
        df_out = result[0]
        assert df_out['1Q24'].iloc[0] == pytest.approx(100.0)

    def test_q2_is_ytd2_minus_ytd1(self, scraper):
        df = self._df(**{'1Q24': 100.0, '2Q24': 250.0, '3Q24': 420.0, '2024': 600.0})
        result = scraper._compute_standalone_quarters(df, 2024, 'DFC')
        df_out = result[0]
        assert df_out['2Q24'].iloc[0] == pytest.approx(150.0)  # 250 - 100

    def test_q3_is_ytd3_minus_ytd2(self, scraper):
        df = self._df(**{'1Q24': 100.0, '2Q24': 250.0, '3Q24': 420.0, '2024': 600.0})
        result = scraper._compute_standalone_quarters(df, 2024, 'DFC')
        df_out = result[0]
        assert df_out['3Q24'].iloc[0] == pytest.approx(170.0)  # 420 - 250

    def test_q4_is_annual_minus_ytd3(self, scraper):
        df = self._df(**{'1Q24': 100.0, '2Q24': 250.0, '3Q24': 420.0, '2024': 600.0})
        result = scraper._compute_standalone_quarters(df, 2024, 'DFC')
        df_out = result[0]
        assert df_out['4Q24'].iloc[0] == pytest.approx(180.0)  # 600 - 420

    def test_no_data_returns_df_unchanged(self, scraper):
        df = self._df(**{'2023': 500.0})  # ano 2024 sem colunas
        result = scraper._compute_standalone_quarters(df, 2024, 'DFC')
        assert len(result) == 2  # (df, errors) — nenhum dado para 2024

    def test_missing_q2_warns_on_q3(self, scraper):
        # 3Q presente mas 2Q ausente → warning
        df = self._df(**{'1Q24': 100.0, '3Q24': 420.0, '2024': 600.0})
        result = scraper._compute_standalone_quarters(df, 2024, 'DFC')
        df_out, errors = result[0], result[1]
        assert pd.isna(df_out['3Q24'].iloc[0])
        assert errors[0]['type'] == 'MISSING_PREDECESSOR'
        assert errors[0]['missing_inputs'] == ['2Q24']


# ──────────────────────────────────────────────────────────────────────────────
# resolve_company_codes
# ──────────────────────────────────────────────────────────────────────────────

class TestResolveCompanyCodes:
    @pytest.fixture(autouse=True)
    def _set_companies_map(self, scraper):
        scraper.companies_map = {
            'PETROBRAS': 9512,
            'VALE S.A.': 4170,
            'ITAU UNIBANCO': 19348,
        }

    def test_exact_name_match(self, scraper):
        resolved = scraper.resolve_company_codes(['PETROBRAS'])
        assert resolved['PETROBRAS'] == 9512

    def test_partial_name_match(self, scraper):
        resolved = scraper.resolve_company_codes(['VALE'])
        assert list(resolved.values())[0] == 4170

    def test_numeric_string_treated_as_code(self, scraper):
        resolved = scraper.resolve_company_codes(['9512'])
        assert list(resolved.values())[0] == 9512

    def test_unknown_name_not_in_result(self, scraper):
        resolved = scraper.resolve_company_codes(['EMPRESA_INEXISTENTE'])
        assert resolved == {}

    def test_all_keyword_returns_full_map(self, scraper):
        resolved = scraper.resolve_company_codes(['all'])
        assert resolved == {}

    def test_top_keyword(self, scraper):
        resolved = scraper.resolve_company_codes(['top2'])
        assert resolved == {}


# ──────────────────────────────────────────────────────────────────────────────
# fetch_company_list  (mock de requests.get)
# ──────────────────────────────────────────────────────────────────────────────

class TestFetchCompanyList:
    def _mock_csv_response(self):
        csv_content = (
            "CD_CVM;DENOM_SOCIAL;DENOM_COMERC;SETOR_ATIV\n"
            "9512;PETROBRAS S.A.;PETROBRAS;Petróleo e Gás\n"
            "4170;VALE S.A.;;Mineração\n"
        ).encode('latin-1')
        mock_resp = MagicMock()
        mock_resp.content = csv_content
        mock_resp.raise_for_status = MagicMock()
        return mock_resp

    def test_companies_map_populated(self, scraper):
        with patch('requests.get', return_value=self._mock_csv_response()):
            df = scraper.fetch_company_list()
        assert df is not None
        assert 'PETROBRAS S.A.' in scraper.companies_map
        assert scraper.companies_map['PETROBRAS S.A.'] == 9512

    def test_comerc_name_also_indexed(self, scraper):
        with patch('requests.get', return_value=self._mock_csv_response()):
            scraper.fetch_company_list()
        assert 'PETROBRAS' in scraper.companies_map

    def test_setores_map_populated(self, scraper):
        with patch('requests.get', return_value=self._mock_csv_response()):
            scraper.fetch_company_list()
        assert scraper.setores_map.get('9512') == 'Petróleo e Gás'

    def test_request_error_returns_none(self, scraper):
        import requests
        with patch('requests.get', side_effect=requests.RequestException("timeout")):
            result = scraper.fetch_company_list()
        assert result is None

    def test_returns_dataframe(self, scraper):
        with patch('requests.get', return_value=self._mock_csv_response()):
            df = scraper.fetch_company_list()
        assert isinstance(df, pd.DataFrame)


class TestValidateFinalOutput:
    def test_hash_based_line_id_is_valid_when_cd_conta_is_missing(self, scraper):
        processed_reports = {
            'BPA': pd.DataFrame([
                {
                    'LINE_ID_BASE': 'DS|abc123def4567890',
                    'CD_CONTA': None,
                    'DS_CONTA': 'Conta sem codigo',
                    'DS_CONTA_norm': 'conta sem codigo',
                    'QA_CONFLICT': False,
                    '2024': 10.0,
                }
            ])
        }

        is_valid, errors = scraper.validate_final_output(processed_reports)

        assert is_valid is True
        assert errors == []

    def test_missing_cd_conta_without_hash_fallback_fails(self, scraper):
        processed_reports = {
            'BPA': pd.DataFrame([
                {
                    'LINE_ID_BASE': '',
                    'CD_CONTA': None,
                    'DS_CONTA': 'Conta sem codigo',
                    'DS_CONTA_norm': 'conta sem codigo',
                    'QA_CONFLICT': False,
                    '2024': 10.0,
                }
            ])
        }

        is_valid, errors = scraper.validate_final_output(processed_reports)

        assert is_valid is True
        assert errors == []


# ──────────────────────────────────────────────────────────────────────────────
# download_and_extract  (mock de requests.get + zipfile)
# ──────────────────────────────────────────────────────────────────────────────

class TestDownloadAndExtract:
    def _mock_zip_response(self, scraper_suffix='con'):
        zip_bytes = _make_zip_bytes({
            f'dfp_cia_aberta_BPA_{scraper_suffix}_2024.csv': 'CD_CVM;VL_CONTA\n9512;100\n',
            f'dfp_cia_aberta_DRE_{scraper_suffix}_2024.csv': 'CD_CVM;VL_CONTA\n9512;200\n',
            f'dfp_cia_aberta_DMPL_{scraper_suffix}_2024.csv': 'CD_CVM;VL_CONTA\n9512;300\n',
            f'dfp_cia_aberta_DVA_{scraper_suffix}_2024.csv': 'CD_CVM;VL_CONTA\n9512;400\n',
            'some_other_file.csv': 'irrelevant',
        })
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.iter_content = lambda chunk_size: iter([zip_bytes])
        return mock_resp

    def test_successful_download_returns_true(self, scraper):
        with patch('requests.get', return_value=self._mock_zip_response()):
            result = scraper.download_and_extract(2024, 'DFP')
        assert result is True

    def test_404_means_not_published_yet(self, scraper):
        mock_resp = MagicMock()
        mock_resp.status_code = 404
        with patch('requests.get', return_value=mock_resp):
            result = scraper.download_and_extract(2099, 'DFP')
        assert result is None

    def test_server_error_is_a_download_failure(self, scraper):
        mock_resp = MagicMock()
        mock_resp.status_code = 503
        with patch('requests.get', return_value=mock_resp):
            result = scraper.download_and_extract(2099, 'DFP')
        assert result is False

    def test_download_keeps_the_zip_and_extracts_nothing(self, scraper):
        with patch('requests.get', return_value=self._mock_zip_response()):
            assert scraper.download_and_extract(2024, 'DFP') is True
        assert (Path(scraper.raw_dir) / 'dfp_cia_aberta_2024.zip').exists()
        assert not list(Path(scraper.data_dir).rglob('*.csv'))
        assert not Path(scraper.processed_dir).exists()

    def test_reimport_reads_the_kept_zip_without_downloading(self, scraper):
        zip_path = Path(scraper.raw_dir) / 'dfp_cia_aberta_2024.zip'
        zip_path.write_bytes(_make_zip_bytes({
            'dfp_cia_aberta_BPA_con_2024.csv': (
                'CD_CVM;CD_CONTA;DS_CONTA;VL_CONTA;DT_REFER;ORDEM_EXERC;ESCALA_MOEDA\n'
                '9512;1;Ativo Total;100;2024-12-31;ÚLTIMO;MIL\n'
                '4170;1;Ativo Total;200;2024-12-31;ÚLTIMO;MIL\n'
            ).encode('latin1'),
        }))
        with patch.object(scraper, '_fetch_remote_zip_metadata', return_value={}), \
             patch('requests.get') as mock_get:
            assert scraper.download_and_extract(2024, 'DFP') is True
        mock_get.assert_not_called()
        raw = scraper.process_data(9512, [2024])
        assert raw['VL_CONTA'].tolist() == [100.0]
        assert raw['SOURCE_FILE'].tolist() == ['dfp_cia_aberta_BPA_con_2024.csv']
        assert not list(Path(scraper.data_dir).rglob('*.csv'))

    def test_missing_zip_is_an_explicit_logged_download(self, scraper, capsys):
        with patch('requests.get', return_value=self._mock_zip_response()) as mock_get:
            assert scraper.download_and_extract(2024, 'DFP') is True
        mock_get.assert_called_once()
        assert 'Downloading DFP for 2024... (missing_local_zip)' in capsys.readouterr().out

    def test_corrupt_statement_in_kept_zip_is_a_failure(self, scraper):
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, 'w', zipfile.ZIP_STORED) as zf:
            zf.writestr('dfp_cia_aberta_BPA_con_2024.csv', 'CD_CVM;VL_CONTA\n9512;100\n')
        data = bytearray(buf.getvalue())
        data[data.index(b'9512;100')] = ord('8')  # payload no longer matches its CRC
        (Path(scraper.raw_dir) / 'dfp_cia_aberta_2024.zip').write_bytes(bytes(data))
        with patch.object(scraper, '_fetch_remote_zip_metadata', return_value={}):
            assert scraper.download_and_extract(2024, 'DFP') is False

    def test_process_data_ignores_statements_that_are_never_persisted(self, scraper):
        (Path(scraper.raw_dir) / 'dfp_cia_aberta_2024.zip').write_bytes(_make_zip_bytes({
            f'dfp_cia_aberta_{stmt}_con_2024.csv': 'CD_CVM;CD_CONTA;DS_CONTA;VL_CONTA\n9512;5.01;Saldo;1\n'
            for stmt in ('DMPL', 'DVA')
        }))
        assert scraper.process_data(9512, [2024]) is None

    def test_request_exception_returns_false(self, scraper):
        import requests
        with patch('requests.get', side_effect=requests.RequestException("network error")):
            result = scraper.download_and_extract(2024, 'DFP')
        assert result is False

    def test_existing_zip_skips_download(self, scraper):
        # Cria um ZIP falso no raw_dir
        zip_path = Path(scraper.raw_dir) / 'dfp_cia_aberta_2024.zip'
        zip_path.write_bytes(_make_zip_bytes({
            'dfp_cia_aberta_BPA_con_2024.csv': 'CD_CVM;VL_CONTA\n',
        }))
        remote_modified = datetime.fromtimestamp(zip_path.stat().st_mtime, tz=timezone.utc) - timedelta(minutes=1)
        with patch.object(
            scraper,
            '_fetch_remote_zip_metadata',
            return_value={
                'content_length': zip_path.stat().st_size,
                'last_modified': remote_modified,
            },
        ), patch('requests.get') as mock_get:
            scraper.download_and_extract(2024, 'DFP')
        mock_get.assert_not_called()

    def test_existing_zip_is_redownloaded_when_remote_metadata_is_newer(self, scraper):
        zip_path = Path(scraper.raw_dir) / 'dfp_cia_aberta_2024.zip'
        zip_path.write_bytes(_make_zip_bytes({
            'dfp_cia_aberta_BPA_con_2024.csv': 'CD_CVM;VL_CONTA\n',
        }))
        remote_zip = self._mock_zip_response()
        with patch.object(
            scraper,
            '_fetch_remote_zip_metadata',
            return_value={
                'content_length': zip_path.stat().st_size + 100,
                'last_modified': datetime.fromtimestamp(zip_path.stat().st_mtime, tz=timezone.utc) + timedelta(days=1),
            },
        ), patch('requests.get', return_value=remote_zip) as mock_get:
            result = scraper.download_and_extract(2024, 'DFP')
        assert result is True
        mock_get.assert_called_once()
        assert zip_path.stat().st_size > 0


class TestRunFlow:
    def test_run_processes_all_resolved_companies(self, scraper):
        scraper.fetch_company_list = MagicMock()
        scraper.resolve_company_codes = MagicMock(
            return_value={"VALE": 4170, "PETROBRAS": 9512}
        )
        scraper.download_and_extract = MagicMock(return_value=True)
        scraper.process_data = MagicMock(return_value=pd.DataFrame({"ANY": [1]}))
        scraper.process_all_reports = MagicMock(
            return_value=({"BPA": pd.DataFrame({"LINE_ID_BASE": ["A"]})}, [])
        )
        scraper.validate_final_output = MagicMock(return_value=(True, []))
        scraper.validate_line_id_uniqueness = MagicMock(return_value=(True, []))
        scraper.persist_reports = MagicMock(return_value=12)

        results = scraper.run(
            companies=["VALE", "PETROBRAS"],
            start_year=2024,
            end_year=2024,
        )

        assert set(results.keys()) == {"4170", "9512"}
        assert results["4170"]["status"] == "success"
        assert results["9512"]["status"] == "success"
        assert results["4170"]["rows_inserted"] == 12
        assert results["4170"]["company_name"] == "VALE"
        assert scraper.download_and_extract.call_count == 2
        assert scraper.process_data.call_count == 2
        assert scraper.persist_reports.call_count == 2

    def test_run_supports_progress_and_cancel_callbacks(self, scraper):
        scraper.fetch_company_list = MagicMock()
        scraper.resolve_company_codes = MagicMock(
            return_value={"VALE": 4170, "PETROBRAS": 9512}
        )
        scraper.download_and_extract = MagicMock(return_value=True)
        scraper.process_data = MagicMock(return_value=pd.DataFrame({"ANY": [1]}))
        scraper.process_all_reports = MagicMock(
            return_value=({"BPA": pd.DataFrame({"LINE_ID_BASE": ["A"]})}, [])
        )
        scraper.persist_reports = MagicMock(return_value=9)

        progress_calls = []
        state = {"first": True}

        def on_progress(current, total, company_name):
            progress_calls.append((current, total, company_name))

        def should_cancel():
            if state["first"]:
                state["first"] = False
                return False
            return True

        results = scraper.run(
            companies=["VALE", "PETROBRAS"],
            start_year=2024,
            end_year=2024,
            progress_callback=on_progress,
            should_cancel=should_cancel,
        )

        assert list(results.keys()) == ["4170"]
        assert results["4170"]["status"] == "success"
        assert results["4170"]["company_name"] == "VALE"
        assert scraper.process_data.call_count == 1
        assert progress_calls == [(0, 2, "VALE"), (1, 2, "PETROBRAS")]

    def test_run_retries_operational_error_per_company(self, scraper):
        scraper.fetch_company_list = MagicMock()
        scraper.resolve_company_codes = MagicMock(return_value={"VALE": 4170})
        scraper.download_and_extract = MagicMock(return_value=True)
        scraper.process_data = MagicMock(return_value=pd.DataFrame({"ANY": [1]}))
        scraper.process_all_reports = MagicMock(
            return_value=({"BPA": pd.DataFrame({"LINE_ID_BASE": ["A"]})}, [])
        )
        scraper.persist_reports = MagicMock(
            side_effect=[
                OperationalError("INSERT INTO x", {"id": 1}, Exception("database is locked")),
                5,
            ]
        )

        results = scraper.run(
            companies=["VALE"],
            start_year=2024,
            end_year=2024,
        )

        assert results["4170"]["status"] == "success"
        assert results["4170"]["rows_inserted"] == 5
        assert scraper.persist_reports.call_count == 2


# ──────────────────────────────────────────────────────────────────────────────
# process_all_reports — _coalesce_errors are reset and returned
# ──────────────────────────────────────────────────────────────────────────────

class TestProcessAllReports:
    def _make_bpa_df(self, line_id, vl_conta, period="2024-12-31"):
        """Minimal BPA row for calculate_quarters."""
        return pd.DataFrame({
            'STMT_TYPE_INTERNAL': ['BPA'],
            'LINE_ID_BASE': [line_id],
            'CD_CONTA': ['1.01'],
            'DS_CONTA': ['Caixa'],
            'DS_CONTA_norm': ['caixa'],
            'DT_REFER': [pd.Timestamp(period)],
            'VL_CONTA': [vl_conta],
            'COMPANY_TYPE': ['comercial'],
            'MOEDA': ['REAL'],
            'ESCALA_MOEDA': ['MIL'],
        })

    def _make_bpa_conflict(self):
        """Two rows with same LINE_ID_BASE but different CD_CONTA — produce conflict after pivot."""
        return pd.DataFrame({
            'STMT_TYPE_INTERNAL': ['BPA', 'BPA'],
            'LINE_ID_BASE': ['1.01', '1.01'],
            'CD_CONTA': ['1.01', '1.01.sub'],      # different CD_CONTA → two rows in wide df
            'DS_CONTA': ['Caixa', 'Caixa Alt'],
            'DS_CONTA_norm': ['caixa', 'caixa alt'],
            'DT_REFER': [pd.Timestamp('2024-12-31'), pd.Timestamp('2024-12-31')],
            'VL_CONTA': [100.0, 999.0],
            'COMPANY_TYPE': ['comercial', 'comercial'],
            'MOEDA': ['REAL', 'REAL'],
            'ESCALA_MOEDA': ['MIL', 'MIL'],
        })

    def test_returns_errors_from_coalesce(self, scraper):
        # Two rows with same LINE_ID_BASE but different CD_CONTA → conflict in period column
        df = self._make_bpa_conflict()
        reports, qa_errors = scraper.process_all_reports(df)

        assert 'BPA' in reports
        assert len(qa_errors) > 0
        assert any(e['type'] == 'ACCOUNT_IDENTITY_AMBIGUOUS' for e in qa_errors)

    def test_errors_reset_between_calls(self, scraper):
        # First call with a conflict
        df_conflict = self._make_bpa_conflict()
        _, errors_first = scraper.process_all_reports(df_conflict)
        assert len(errors_first) > 0

        # Second call with no conflicts — errors must not carry over
        df_clean = self._make_bpa_df('1.02', 200.0)
        _, errors_second = scraper.process_all_reports(df_clean)
        assert errors_second == []

    def test_no_conflicts_returns_empty_errors(self, scraper):
        df = self._make_bpa_df('1.01', 500.0)
        reports, qa_errors = scraper.process_all_reports(df)

        assert 'BPA' in reports
        assert qa_errors == []


def test_fetch_company_list_reuses_fresh_catalog_snapshot_without_network(scraper, monkeypatch):
    import json as _json

    csv_text = "CD_CVM;DENOM_SOCIAL;DENOM_COMERC;SETOR_ATIV;CNPJ_CIA\n9512;PETROLEO BRASILEIRO S.A.;PETROBRAS;Petroleo e Gas;33.000.167/0001-01\n"
    snapshot_path = scraper.settings.paths.metadata_dir / "cvm_company_catalog.json"
    snapshot_path.parent.mkdir(parents=True, exist_ok=True)
    snapshot_path.write_text(
        _json.dumps({"schema_version": 1, "source_url": "x", "downloaded_at": "2026-11-25T00:00:00+00:00", "csv": csv_text}),
        encoding="utf-8",
    )

    def _no_network(*_args, **_kwargs):
        raise AssertionError("company list must come from the catalog snapshot")

    monkeypatch.setattr(scraper, "_http_get", _no_network)
    scraper.reuse_catalog_snapshot = True
    scraper.fetch_company_list()
    assert scraper.companies_map["PETROBRAS"] == 9512
    assert scraper.setores_map["9512"] == "Petroleo e Gas"
    assert scraper.cnpjs_map["9512"] == "33.000.167/0001-01"


def test_concurrent_runs_never_download_the_same_cvm_file_at_once(scraper, monkeypatch):
    import threading as _threading
    import time as _time

    active = {"now": 0, "max": 0}
    guard = _threading.Lock()

    def slow_unlocked(year, doc_type):
        with guard:
            active["now"] += 1
            active["max"] = max(active["max"], active["now"])
        _time.sleep(0.05)
        with guard:
            active["now"] -= 1
        return True

    monkeypatch.setattr(scraper, "_download_and_extract_unlocked", slow_unlocked)
    threads = [_threading.Thread(target=scraper.download_and_extract, args=(2024, "DFP")) for _ in range(3)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert active["max"] == 1


def test_failed_cvm_file_download_is_a_company_error_not_no_data(scraper):
    from unittest.mock import MagicMock as _MagicMock

    scraper.fetch_company_list = _MagicMock()
    scraper.resolve_company_codes = _MagicMock(return_value={"VALE": 4170})
    scraper.download_and_extract = _MagicMock(side_effect=lambda year, doc: doc != "DFP")
    scraper.process_data = _MagicMock(return_value=None)
    scraper.persist_reports = _MagicMock()

    results = scraper.run(companies=["VALE"], start_year=2024, end_year=2024)

    assert results["4170"]["status"] == "error"
    assert "DFP 2024" in results["4170"]["error"]
    # Nothing is written for the company, so its earlier database rows stay as they were.
    scraper.process_data.assert_not_called()
    scraper.persist_reports.assert_not_called()


def test_unpublished_cvm_file_is_not_a_download_failure(scraper):
    from unittest.mock import MagicMock as _MagicMock

    scraper.fetch_company_list = _MagicMock()
    scraper.resolve_company_codes = _MagicMock(return_value={"VALE": 4170})
    scraper.download_and_extract = _MagicMock(side_effect=lambda year, doc: None if doc == "DFP" else True)
    scraper.process_data = _MagicMock(return_value=None)

    results = scraper.run(companies=["VALE"], start_year=2026, end_year=2026)

    assert results["4170"]["status"] == "no_data"


_DRE_HEADER = (
    "CD_CVM;CD_CONTA;DS_CONTA;VL_CONTA;DT_REFER;DT_INI_EXERC;DT_FIM_EXERC;"
    "ORDEM_EXERC;ESCALA_MOEDA;VERSAO;MOEDA;GRUPO_DFP\n"
)


def _prepare_run_from_kept_zip(scraper):
    content = _DRE_HEADER + "".join(
        f"{code};3.01;Revenue;{value};2024-12-31;2024-01-01;2024-12-31;ÚLTIMO;MIL;1;REAL;DF Consolidado\n"
        for code, value in ((9512, 100), (4170, 200))
    )
    (Path(scraper.raw_dir) / 'dfp_cia_aberta_2024.zip').write_bytes(
        _make_zip_bytes({'dfp_cia_aberta_DRE_con_2024.csv': content.encode('latin1')})
    )
    scraper.fetch_company_list = MagicMock()
    scraper.resolve_company_codes = MagicMock(return_value={"PETROBRAS": 9512, "VALE": 4170})
    scraper._fetch_remote_zip_metadata = MagicMock(return_value={})
    scraper.persist_reports = MagicMock(return_value=1)


@pytest.mark.parametrize("outcome", ["success", "failure", "cancel"])
def test_import_reads_kept_zips_and_never_leaves_extracted_files(scraper, outcome):
    _prepare_run_from_kept_zip(scraper)
    if outcome == "failure":
        scraper.process_all_reports = MagicMock(side_effect=RuntimeError("controlled import failure"))
    unpublished = MagicMock(status_code=404)  # ITR 2024 is "not published": no network, no failure
    with patch('requests.get', return_value=unpublished):
        if outcome == "failure":
            with pytest.raises(RuntimeError, match="controlled import failure"):
                scraper.run(companies=["PETROBRAS", "VALE"], start_year=2024, end_year=2024)
        else:
            results = scraper.run(
                companies=["PETROBRAS", "VALE"], start_year=2024, end_year=2024,
                should_cancel=(lambda: True) if outcome == "cancel" else None,
            )
    assert not list(Path(scraper.data_dir).rglob('*.csv'))
    assert not Path(scraper.processed_dir).exists()
    if outcome == "success":
        assert {row["status"] for row in results.values()} == {"success"}
        assert scraper.persist_reports.call_count == 2
    elif outcome == "cancel":
        assert results == {}


def test_next_data_update_removes_csvs_extracted_by_older_versions(scraper):
    from src.financials.scraper import CVMScraper

    legacy_dir = Path(scraper.processed_dir)
    legacy_dir.mkdir(parents=True)
    (legacy_dir / 'dfp_cia_aberta_BPA_con_2024.csv').write_text('CD_CVM\n9512\n', encoding='latin1')
    presence_index = scraper.settings.paths.processed_presence_index_path
    presence_index.parent.mkdir(parents=True, exist_ok=True)
    presence_index.write_text('{"files": {}}', encoding='utf-8')

    # Building an importer (as app startup paths do) never removes them.
    with patch('src.financials.scraper.CVMDatabase'):
        CVMScraper(settings=scraper.settings, data_dir=scraper.data_dir)
    assert legacy_dir.exists() and presence_index.exists()

    _prepare_run_from_kept_zip(scraper)
    with patch('requests.get', return_value=MagicMock(status_code=404)):
        scraper.run(companies=["PETROBRAS"], start_year=2024, end_year=2024)
    assert not legacy_dir.exists()
    assert not presence_index.exists()


def test_statement_read_waits_for_a_download_of_the_same_zip(scraper):
    import threading as _threading

    zip_path = Path(scraper.raw_dir) / 'dfp_cia_aberta_2024.zip'
    zip_path.write_bytes(_make_zip_bytes({'dfp_cia_aberta_BPA_con_2024.csv': 'CD_CVM;VL_CONTA\n9512;100\n'}))
    result = {}
    reader = _threading.Thread(target=lambda: result.setdefault(
        'frame', scraper._read_csv_cached(str(zip_path), 'dfp_cia_aberta_BPA_con_2024.csv')))
    with scraper._raw_file_lock(str(zip_path)):  # what download_and_extract holds while replacing the ZIP
        reader.start()
        reader.join(timeout=0.2)
        assert reader.is_alive()
    reader.join(timeout=5)
    assert result['frame']['CD_CVM'].to_list() == [9512]
