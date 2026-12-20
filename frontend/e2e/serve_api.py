"""Seed the isolated local PostGIS smoke DB and run the unchanged Flask API.

Only geocoding is fixed to Golden bounds; repository queries and details use PostGIS.
Never point this helper at an owner or production database.
"""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from urllib.parse import urlparse

import geopandas as gpd
from shapely.geometry import shape

ROOT = Path(__file__).resolve().parents[2]
url = os.environ.get('DATABASE_URL', '')
parsed = urlparse(url)
if (parsed.hostname not in ('localhost', '127.0.0.1') or parsed.port != 55469
        or parsed.path != '/serpe_smoke_p1'):
    raise SystemExit('Run bash frontend/e2e/setup_db.sh, then use the isolated '
                     'smoke database at localhost:55469/serpe_smoke_p1')
fixture = json.loads((Path(__file__).parent / 'fixtures/golden-roads.geojson').read_text())
rows = [dict(feature['properties'], geometry=shape(feature['geometry'])) for feature in fixture['features']]
with tempfile.TemporaryDirectory() as directory:
    parquet = Path(directory) / 'golden-roads.parquet'
    gpd.GeoDataFrame(rows, crs='EPSG:4326').to_parquet(parquet, index=False)
    subprocess.run([sys.executable, str(ROOT / 'backend/pipeline/load_roads_to_postgis.py'),
                    '--input', str(parquet), '--region', 'F0-Golden-fixture'], check=True)

os.environ['SERPE_DATA_SOURCE'] = 'postgis'
os.environ['SERPE_ENABLE_PARQUET_FALLBACK'] = 'false'
sys.path.insert(0, str(ROOT / 'backend'))
os.chdir(ROOT / 'backend')
from core import geocoding_service
from api.main import app
geocoding_service._cache_put(geocoding_service.normalize_place('Golden, CO, USA'),
                            (-105.6, 39.55, -105.05, 40.18))
app.run(host='127.0.0.1', port=5050, debug=False)
