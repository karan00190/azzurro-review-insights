from pathlib import Path
from tempfile import TemporaryDirectory

from fastapi import FastAPI

from scripts.seed_dashboard_demo import seed
from src.api.main import create_app

_demo_dir = TemporaryDirectory()
database = Path(_demo_dir.name) / "dashboard-demo.sqlite3"
seed(database)

app: FastAPI = create_app(database)