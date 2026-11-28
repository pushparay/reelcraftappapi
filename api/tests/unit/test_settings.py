"""Production settings: SQLite fallback and Render auto-configuration (run in a fresh interpreter)."""
import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]


def load_production_settings(tmp_path, **env):
    script = (
        "import django, json; django.setup(); from django.conf import settings as s; "
        "print(json.dumps({'engine': s.DATABASES['default']['ENGINE'], 'name': str(s.DATABASES['default']['NAME']),"
        " 'hosts': s.ALLOWED_HOSTS, 'public': s.PUBLIC_API_BASE_URL}))"
    )
    base = {k: v for k, v in os.environ.items() if not k.startswith(("DJANGO", "DATABASE", "POSTGRES", "RENDER"))}
    base.update({"DJANGO_SETTINGS_MODULE": "reelcraftappapi.settings", "DJANGO_ENV": "production",
                 "SECRET_KEY": "x" * 50, "ALLOW_LOCAL_STORAGE": "true", "DATA_DIR": str(tmp_path), **env})
    out = subprocess.run([sys.executable, "-c", script], cwd=ROOT, env=base, capture_output=True, text=True)
    assert out.returncode == 0, out.stderr[-800:]
    return json.loads(out.stdout.strip().splitlines()[-1])


def test_production_falls_back_to_sqlite_in_data_dir(tmp_path):
    cfg = load_production_settings(tmp_path, ALLOWED_HOSTS="api.example.com",
                                   PUBLIC_API_BASE_URL="https://api.example.com")
    assert cfg["engine"] == "django.db.backends.sqlite3"
    assert cfg["name"] == str(tmp_path / "db.sqlite3")


def test_production_uses_database_url_when_set(tmp_path):
    cfg = load_production_settings(tmp_path, ALLOWED_HOSTS="api.example.com",
                                   PUBLIC_API_BASE_URL="https://api.example.com",
                                   DATABASE_URL="postgres://u:p@db:5432/reelcraft")
    assert cfg["engine"] == "django.db.backends.postgresql"


def test_render_hostname_and_url_are_picked_up(tmp_path):
    cfg = load_production_settings(tmp_path, RENDER_EXTERNAL_HOSTNAME="reelcraft-api.onrender.com",
                                   RENDER_EXTERNAL_URL="https://reelcraft-api.onrender.com")
    assert "reelcraft-api.onrender.com" in cfg["hosts"]
    assert cfg["public"] == "https://reelcraft-api.onrender.com"
