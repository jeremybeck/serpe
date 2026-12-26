#!/usr/bin/env python3
"""Run read-only API integration tests on the dedicated local A1 fixture."""
import os
from pathlib import Path
import subprocess
import argparse
parser=argparse.ArgumentParser(description=__doc__)
parser.add_argument('--colorado',action='store_true',help='Run full-build search relevance tests.')
args=parser.parse_args()
env={k:v for k,v in os.environ.items() if not k.startswith('PG')}
env['DATABASE_URL']='postgresql://serpe:serpe_dev_password@127.0.0.1:55475/'+('serpe_a1_colorado' if args.colorado else 'serpe_a1_test')
env['MPLCONFIGDIR']=str(Path(__file__).resolve().parents[1]/'data/a1/mplconfig')
test='backend/test_search_relevance_postgis.py' if args.colorado else 'backend/test_browse_postgis.py'
raise SystemExit(subprocess.call(['python','-m','pytest','-m','postgis',test],env=env,cwd=Path(__file__).resolve().parents[2]))
