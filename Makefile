PYTHON ?= python3
VENV_PYTHON ?= .venv/bin/python

.PHONY: setup scrape serve test

setup:
	$(PYTHON) -m venv .venv
	$(VENV_PYTHON) -m pip install -r requirements.txt
	$(VENV_PYTHON) -m src.storage.db

scrape:
	$(VENV_PYTHON) -m src.scraper.cli scrape

serve:
	$(VENV_PYTHON) -m uvicorn src.api.main:app --host 127.0.0.1 --port 8000

test:
	$(VENV_PYTHON) -m pytest -q
