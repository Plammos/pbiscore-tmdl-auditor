.PHONY: install test run lint clean

install:
	pip install -r pbi-score/requirements.txt

test:
	pytest pbi-score/tests/ -v --tb=short

run:
	cd pbi-score && python -m uvicorn app.main:app --reload --host 0.0.0.0 --port 8001

lint:
	python -m py_compile pbi-score/app/main.py
	python -m py_compile pbi-score/app/engine/audit.py

clean:
	find . -type d -name __pycache__ -exec rm -rf {} +
	find . -type f -name "*.pyc" -delete
