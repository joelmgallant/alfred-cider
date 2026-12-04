PYTHON := /usr/bin/python3
BUNDLE_ID := dev.joelgallant.alfred-cider
ALFRED_WORKFLOWS := $(HOME)/Library/Application Support/Alfred/Alfred.alfredpreferences/workflows
LINK := $(ALFRED_WORKFLOWS)/$(BUNDLE_ID)
CIDER_ICNS := /Applications/Cider.app/Contents/Resources/electron.icns
DIST := dist/Cider.alfredworkflow

.PHONY: test lint build link unlink clean

test:
	PYTHONPATH=src $(PYTHON) -m unittest discover -s tests -v

lint:
	plutil -lint info.plist

icon.png:
	sips -s format png --resampleHeightWidth 256 256 "$(CIDER_ICNS)" --out icon.png

build: test lint icon.png
	rm -f $(DIST)
	mkdir -p dist
	zip -q -r $(DIST) info.plist icon.png src -x '*/__pycache__/*' '*.pyc'

link: icon.png
	ln -sfn "$(CURDIR)" "$(LINK)"

unlink:
	if [ -L "$(LINK)" ]; then rm "$(LINK)"; fi

clean:
	rm -rf dist icon.png
	find . -name __pycache__ -type d -prune -exec rm -rf {} +
