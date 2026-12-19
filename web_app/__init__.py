"""
FutureWallet Web Dashboard - ortak şema/statik dizin erişimi.

Rotaların tek kaynağı api/routers/web.py (v8 P7: eski mount_web çifti silindi).
"""

from pathlib import Path

from fastapi.templating import Jinja2Templates

PROJECT_ROOT = Path(__file__).resolve().parent.parent
TEMPLATE_DIR = PROJECT_ROOT / "web_app" / "templates"
STATIC_DIR = PROJECT_ROOT / "web_app" / "static"

templates = Jinja2Templates(directory=str(TEMPLATE_DIR))
