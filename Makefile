PYTHON := /usr/bin/python3
BUNDLE_ID := dev.joelgallant.alfred-cider
ALFRED_WORKFLOWS := $(HOME)/Library/Application Support/Alfred/Alfred.alfredpreferences/workflows
LINK := $(ALFRED_WORKFLOWS)/$(BUNDLE_ID)
DIST := dist/Cider.alfredworkflow

.PHONY: test lint icon build link unlink clean

test:
	PYTHONPATH=src $(PYTHON) -m unittest discover -s tests -v

lint:
	plutil -lint info.plist

# icon.png is committed; rerun after editing icon.svg (needs librsvg: brew install librsvg)
icon:
	rsvg-convert -w 512 -h 512 icon.svg -o icon.png

build: test lint
	rm -f $(DIST)
	mkdir -p dist
	zip -q -r $(DIST) info.plist icon.png src -x '*/__pycache__/*' '*.pyc'

link:
	ln -sfn "$(CURDIR)" "$(LINK)"

unlink:
	if [ -L "$(LINK)" ]; then rm "$(LINK)"; fi

clean:
	rm -rf dist
	find . -name __pycache__ -type d -prune -exec rm -rf {} +
