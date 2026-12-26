"""Read the implementer's isolated A1 Colorado DB; never load or migrate data.

Run from this checkout. Port 55475/container serpe-postgis-a1-int74 is the
implementer's retained local Colorado build. No caller URL is accepted.
"""
import os
from pathlib import Path
import sys

for key in list(os.environ):
    if key.startswith('PG'):
        del os.environ[key]
os.environ['DATABASE_URL'] = 'postgresql://serpe:serpe_dev_password@127.0.0.1:55475/serpe_a1_colorado'
os.environ['SERPE_DATA_SOURCE'] = 'postgis'
os.environ['SERPE_ENABLE_PARQUET_FALLBACK'] = 'false'
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'backend'))
os.chdir(ROOT / 'backend')
from api.main import app
app.run(host='127.0.0.1', port=5056, debug=False)
