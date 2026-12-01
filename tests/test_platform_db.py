# -*- coding: utf-8 -*-
from __future__ import annotations

from dataclasses import replace

import pytest

from src.platform.db import build_engine
from src.platform.settings import build_settings


def test_build_engine_accepts_a_sqlite_database_url(tmp_path):
    settings = replace(build_settings(project_root=tmp_path), database_url=f"sqlite:///{tmp_path / 'x.db'}")

    assert build_engine(settings).dialect.name == "sqlite"


def test_build_engine_rejects_a_non_sqlite_database_url(tmp_path):
    # #682: the external PostgreSQL path is retired; only SQLite is supported.
    settings = replace(build_settings(project_root=tmp_path), database_url="postgresql://u:secret@host/db")

    with pytest.raises(ValueError, match="only SQLite") as excinfo:
        build_engine(settings)
    assert "secret" not in str(excinfo.value)


def test_cvm_database_rejects_a_non_sqlite_database_url(monkeypatch, tmp_path):
    from src.financials.database import CVMDatabase

    monkeypatch.setenv("DATABASE_URL", "postgresql://u:secret@host/db")

    with pytest.raises(ValueError, match="only SQLite"):
        CVMDatabase(str(tmp_path / "x.db"))
