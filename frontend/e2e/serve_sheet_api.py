"""Read the retained local P4 Colorado run; never load, migrate or accept a DB URL."""
import argparse
import os
from pathlib import Path
import sys

parser=argparse.ArgumentParser(description=__doc__)
parser.add_argument('--host',default='127.0.0.1',choices=['127.0.0.1','0.0.0.0'])
parser.add_argument('--frontend-origin',default='http://127.0.0.1:3117')
args=parser.parse_args()
for key in list(os.environ):
    if key.startswith('PG'):del os.environ[key]
ROOT=Path(__file__).resolve().parents[2]
os.environ.update(DATABASE_URL='postgresql://serpe:serpe_dev_password@127.0.0.1:55476/serpe_p4',
    SERPE_DATA_SOURCE='postgis',SERPE_ENABLE_PARQUET_FALLBACK='false',
    SERPE_CORS_ORIGINS=args.frontend_origin,OPENROUTESERVICE_API_KEY='',
    MPLCONFIGDIR=str(ROOT/'backend/data/f2/mplconfig'))
sys.path.insert(0,str(ROOT/'backend'));os.chdir(ROOT/'backend')
from api.main import app
app.run(host=args.host,port=5058,debug=False)
