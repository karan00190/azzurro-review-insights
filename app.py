from pathlib import Path
from tempfile import TemporaryDirectory

from fastapi import FastAPI

from scripts.load_review_sample import load_sample
from src.api.main import create_app

_sample_dir = TemporaryDirectory()
database = Path(_sample_dir.name) / "review-sample.sqlite3"
load_sample(database)

app: FastAPI = create_app(database)