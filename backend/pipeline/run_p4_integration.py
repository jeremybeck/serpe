#!/usr/bin/env python3
"""Run destructive checks only on the implementer's fixed isolated P4 fixture DB."""
import os
from pathlib import Path
import subprocess
env={k:v for k,v in os.environ.items() if not k.startswith('PG')}
env['SERPE_P4_TESTS']='1'
env['MPLCONFIGDIR']=str(Path(__file__).resolve().parents[1]/'data/p4/mplconfig')
raise SystemExit(subprocess.call(['python','-m','pytest','-m','postgis','backend/test_replace_postgis.py','-q'],
    env=env,cwd=Path(__file__).resolve().parents[2]))
