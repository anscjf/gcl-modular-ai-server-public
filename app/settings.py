"""Load server-only local settings without exposing values to the frontend."""
import os
from pathlib import Path
def load():
    p=Path(__file__).resolve().parents[1]/'.env'
    if p.exists():
        for line in p.read_text(encoding='utf-8-sig').splitlines():
            if line.strip() and not line.lstrip().startswith('#') and '=' in line:
                key,value=line.split('=',1)
                if key.strip().replace('_','').isalnum():os.environ.setdefault(key.strip(),value.strip().strip('"').strip("'"))
load()
