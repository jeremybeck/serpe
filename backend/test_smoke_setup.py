"""Connection-free regression checks for the isolated browser fixture tools."""
import os
from pathlib import Path
import runpy
import subprocess
import sys
from unittest.mock import MagicMock

import pytest

E2E = Path(__file__).resolve().parents[1] / 'frontend/e2e'
BASE = 'postgresql://serpe:serpe_dev_password@localhost:55469/serpe_smoke_p1'


@pytest.mark.parametrize('url', [
    BASE + '?dbname=other_fixture',
    BASE + '?host=example.invalid',
    BASE + '?hostaddr=192.0.2.1',
    BASE + '?port=5432',
    BASE + '?service=other_fixture',
    BASE + '#fragment',
    BASE.replace('/serpe_smoke_p1', '/serpe'),
    BASE.replace('postgresql:', 'postgresql+psycopg:'),
    BASE.replace('localhost', 'example.invalid'),
])
def test_helper_rejects_target_options_before_loader(monkeypatch, url):
    monkeypatch.setenv('DATABASE_URL', url)
    monkeypatch.setitem(sys.modules, 'geopandas', MagicMock())
    def no_database(*args, **kwargs):
        pytest.fail('Helper attempted loader/database access for a rejected URL')
    monkeypatch.setattr(subprocess, 'run', no_database)
    with pytest.raises(SystemExit, match='isolated smoke database'):
        runpy.run_path(str(E2E / 'serve_api.py'))


def test_helper_constrains_loader_environment(monkeypatch):
    monkeypatch.setenv('DATABASE_URL', BASE)
    monkeypatch.setenv('PGHOSTADDR', '192.0.2.1')
    monkeypatch.setenv('PGSERVICE', 'other_fixture')
    monkeypatch.setenv('PGDATABASE', 'other_fixture')
    monkeypatch.setattr(os, 'environ', dict(os.environ))
    monkeypatch.setitem(sys.modules, 'geopandas', MagicMock())
    class LoaderReached(Exception):
        pass
    def inspect_loader(*args, **kwargs):
        assert os.environ['DATABASE_URL'] == BASE.replace('localhost', '127.0.0.1')
        assert not any(key.startswith('PG') for key in os.environ)
        raise LoaderReached
    monkeypatch.setattr(subprocess, 'run', inspect_loader)
    with pytest.raises(LoaderReached):
        runpy.run_path(str(E2E / 'serve_api.py'))


def test_setup_and_bootstrap_select_only_forward_migrations(tmp_path):
    # Exercise the actual shell script without starting Docker or connecting.
    docker = tmp_path / 'docker'
    docker.write_text('#!/bin/sh\nif [ "$1" = compose ]; then\n  cat >> "$SMOKE_SQL_LOG"\nfi\n')
    docker.chmod(0o755)
    log = tmp_path / 'selected.sql'
    subprocess.run(['bash', str(E2E / 'setup_db.sh')], check=True,
                   env={**os.environ, 'PATH': f'{tmp_path}:{os.environ["PATH"]}',
                        'SMOKE_SQL_LOG': str(log)}, stdin=subprocess.DEVNULL)
    sql = log.read_text().lower()
    assert 'add column if not exists stretch_id' in sql
    assert 'create index if not exists roads_geom_gix' in sql
    assert 'drop index' not in sql
    compose = (E2E / 'docker-compose.yml').read_text()
    assert '../../backend/migrations:/docker-entrypoint-initdb.d' not in compose
    assert '005_road_identity_attributes.sql' in compose
    assert '006_road_surface.sql' in compose
    assert '007_turn_scores.sql' in compose
    assert '008_sections_coverage.sql' in compose
    assert '009_browse_search.sql' in compose
