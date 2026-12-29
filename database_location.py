"""Persistent local database location shared by launcher, export and migration."""
import json,os
from pathlib import Path

def app_home():
    return Path(os.environ.get('LOCALAPPDATA',str(Path.home()/'.local'/'share')))/'ScalpRadar'

def config_path():
    return app_home()/'database-location.json'

def canonical():
    return app_home()/'data'/'signals.sqlite3'

def configured():
    override=os.environ.get('SCANNER_DB')
    if override:
        return Path(override).resolve()
    cfg=config_path()
    if not cfg.exists():return None
    try:
        p=Path(json.loads(cfg.read_text(encoding='utf-8'))['database'])
        if not p.is_absolute():raise ValueError('database path must be absolute')
        return p
    except (OSError,ValueError,KeyError,TypeError) as e:
        raise RuntimeError('Invalid saved database location; refusing fallback: '+str(cfg)) from e

def selected_database(root):
    """Explicit override, then the three-folder installation, then saved preferences."""
    if os.environ.get('SCANNER_DB'):
        return configured()
    root = Path(root).resolve()
    if root.name.lower() == 'main' and (root.parent / 'trial').is_dir():
        return root.parent / 'database' / 'signals.sqlite3'
    if (root / 'database').is_dir():
        return root / 'database' / 'signals.sqlite3'
    return configured()


def existing_database(root):
    selected=selected_database(root)
    if selected is not None:
        if not selected.is_file():raise RuntimeError('Configured database missing; reconnect drive or correct location: '+str(selected))
        return selected
    default=canonical()
    if default.is_file():return default
    old=Path(root)/'data'/'signals.sqlite3'
    if old.is_file():return old
    raise RuntimeError('No existing Scalp Radar database found')

def scanner_database(root):
    """Only a standalone first run or explicit initialization may create a new DB."""
    selected = selected_database(root)
    if selected is not None:
        if not selected.is_file() and os.getenv('SCANNER_ALLOW_NEW_DB') != '1':
            raise RuntimeError('Configured database missing: ' + str(selected))
        return selected
    return canonical() if canonical().is_file() else Path(root) / 'data' / 'signals.sqlite3'


def save_location(path):
    path=Path(path).resolve()
    if not path.is_file():raise RuntimeError('Cannot select missing database')
    cfg=config_path()
    cfg.parent.mkdir(parents=True,exist_ok=True)
    temp=cfg.with_suffix('.tmp')
    try:
        temp.write_text(json.dumps({'database':str(path)},indent=2),encoding='utf-8')
        os.replace(temp,cfg)
    finally:
        if temp.exists():temp.unlink()
