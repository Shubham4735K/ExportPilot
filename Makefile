PYTHON ?= python

.PHONY: test chunk ingest eval-retrieval eval load-rates api

test:
	$(PYTHON) -m pytest -q

chunk:
	$(PYTHON) scripts/chunk_corpus.py

ingest: chunk
	$(PYTHON) -c "import sys; sys.path.insert(0, 'backend'); from ingest.load_chunks import main; sys.exit(main())"

eval-retrieval:
	$(PYTHON) scripts/eval_retrieval.py

eval:
	$(PYTHON) scripts/eval.py

load-rates:
	@echo "Rates are loaded directly from data/rates/*.csv by CsvRateRepository (see backend/migrations/001_init.sql for Postgres COPY)."

api:
	$(PYTHON) -m uvicorn app.main:app --reload --app-dir backend
