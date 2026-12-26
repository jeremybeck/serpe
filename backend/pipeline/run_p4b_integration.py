"""Run only the destructive P4b checks on its fixed isolated database."""
import os
from pathlib import Path
import subprocess
env={k:v for k,v in os.environ.items() if not k.startswith('PG')}
env['SERPE_P4B_TESTS']='1'
env['MPLCONFIGDIR']=str(Path(__file__).resolve().parents[1]/'data/p4b/mplconfig')
raise SystemExit(subprocess.call(['python','-m','pytest','backend/test_p4b_postgis.py','-q','-x'],env=env,cwd=Path(__file__).resolve().parents[2]))
