PYTHON := /usr/bin/python3

.PHONY: test

test:
	PYTHONPATH=src $(PYTHON) -m unittest discover -s tests -v
