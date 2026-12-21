#!/usr/bin/env python3
"""Run read-only API integration tests on the dedicated local A1 fixture."""
import os
from pathlib import Path
import subprocess
env={k:v for k,v in os.environ.items() if not k.startswith('PG')}
env['DATABASE_URL']='postgresql://serpe:serpe_dev_password@127.0.0.1:55475/serpe_a1_test'
env['MPLCONFIGDIR']=str(Path(__file__).resolve().parents[1]/'data/a1/mplconfig')
raise SystemExit(subprocess.call(['python','-m','pytest','-m','postgis','backend/test_browse_postgis.py'],env=env,cwd=Path(__file__).resolve().parents[2]))
