PY ?= python3
VENV = .venv
CHROME ?= /Applications/Google Chrome.app/Contents/MacOS/Google Chrome

.PHONY: help venv test build eval serve screenshot fetch clean

help:
	@echo "make venv        create .venv with pytest (the code itself needs only the standard library)"
	@echo "make test        run the tests"
	@echo "make build       resolve the sample and write build/graph.json + web/graph.js"
	@echo "make eval        resolver precision/recall -> docs/results.md"
	@echo "make serve       serve web/ on http://localhost:8000 (opening web/index.html directly also works)"
	@echo "make screenshot  refresh docs/screenshot.png with headless Chrome"
	@echo "make fetch       download a fresh sample (set EGE_USER_AGENT to include your contact address)"

venv:
	$(PY) -m venv $(VENV)
	$(VENV)/bin/pip install -q pytest

test:
	@if [ -x $(VENV)/bin/python ]; then $(VENV)/bin/python -m pytest -q; else $(PY) -m pytest -q; fi

build:
	$(PY) -m ege build

eval:
	$(PY) -m ege eval --write docs/results.md

serve: build
	cd web && $(PY) -m http.server 8000

screenshot: build
	"$(CHROME)" --headless=new --disable-gpu --hide-scrollbars --window-size=1400,1000 \
	  --virtual-time-budget=10000 --screenshot="$(CURDIR)/docs/screenshot.png" \
	  "file://$(CURDIR)/web/index.html?focus=org:leidos"

fetch:
	$(PY) -m ege fetch

clean:
	rm -rf build .pytest_cache
	find . -name __pycache__ -type d -prune -exec rm -rf {} +
