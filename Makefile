PY ?= python3
VENV = .venv
CHROME ?= /Applications/Google Chrome.app/Contents/MacOS/Google Chrome
PAGE = file://$(CURDIR)/web/index.html

.PHONY: help venv test demo build eval screenshots fetch clean

help:
	@echo "make demo         build the review data and open web/index.html"
	@echo "make test         run the tests"
	@echo "make build        drift-build + the graph explorer data"
	@echo "make eval         resolver and detector scores -> docs/results.md, docs/drift_results.md"
	@echo "make screenshots  refresh docs/*.png with headless Chrome"
	@echo "make fetch        download fresh samples (needs network; set EGE_USER_AGENT)"

venv:
	$(PY) -m venv $(VENV)
	$(VENV)/bin/pip install -q pytest

test:
	@if [ -x $(VENV)/bin/python ]; then $(VENV)/bin/python -m pytest -q; else $(PY) -m pytest -q; fi

demo:
	$(PY) -m ege demo

build:
	$(PY) -m ege drift-build
	$(PY) -m ege build

eval:
	$(PY) -m ege eval --write docs/results.md
	$(PY) -m ege drift-build

screenshots: build
	"$(CHROME)" --headless=new --hide-scrollbars --window-size=1440,900 --virtual-time-budget=5000 \
	  --screenshot="$(CURDIR)/docs/queue-1440.png" "$(PAGE)?theme=light"
	"$(CHROME)" --headless=new --hide-scrollbars --window-size=1440,900 --virtual-time-budget=5000 \
	  --screenshot="$(CURDIR)/docs/approved-1440.png" "$(PAGE)?theme=light&demo=approve"
	"$(CHROME)" --headless=new --hide-scrollbars --window-size=1440,900 --virtual-time-budget=5000 \
	  --screenshot="$(CURDIR)/docs/queue-1440-dark.png" "$(PAGE)?theme=dark"
	"$(CHROME)" --headless=new --hide-scrollbars --window-size=1400,1000 --virtual-time-budget=10000 \
	  --screenshot="$(CURDIR)/docs/graph-explorer.png" "file://$(CURDIR)/web/graph.html?focus=org:leidos"

fetch:
	$(PY) -m ege fetch
	$(PY) -m ege drift-fetch

clean:
	rm -rf build .pytest_cache
	find . -name __pycache__ -type d -prune -exec rm -rf {} +
