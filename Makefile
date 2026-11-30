# Reproduce everything in the paper.  See README.md for prerequisites.
#   make            data + tests + results + paper numbers   (no Foundry needed)
#   make gas        Foundry gas measurement -> results/gas.csv       (needs Foundry)
#   make all-with-gas   everything, including gas
PY      ?= python3
export PYTHONPATH := $(CURDIR)/src
CONTRACTS := src/contracts
FORGE_STD := v1.9.4
OZ        := v5.1.0

.PHONY: default all-with-gas data test results numbers paper contracts-deps contracts-test gas clean

default: data test results numbers

all-with-gas: data test results gas numbers

data:
	$(PY) -m experiments.generate_data

test:
	$(PY) -m unittest discover -s tests -t . -v

results: data
	$(PY) -m experiments.run_all
	$(PY) -m experiments.dictionary_attack

numbers:
	$(PY) -m experiments.paper_numbers

paper: numbers
	cd paper && pdflatex -interaction=nonstopmode main >/dev/null && bibtex main >/dev/null \
	  && pdflatex -interaction=nonstopmode main >/dev/null && pdflatex -interaction=nonstopmode main | tail -1

contracts-deps:
	cd $(CONTRACTS) && ( test -d lib/forge-std || forge install --no-git foundry-rs/forge-std@$(FORGE_STD) ) \
	  && ( test -d lib/openzeppelin-contracts || forge install --no-git OpenZeppelin/openzeppelin-contracts@$(OZ) )

contracts-test: contracts-deps
	cd $(CONTRACTS) && forge build && forge test -vv

gas: contracts-deps
	cd $(CONTRACTS) && forge test --match-contract GasTest -vv
	cp $(CONTRACTS)/gas-results/gas.csv results/gas.csv
	forge --version > results/forge_version.txt

clean:
	rm -f paper/*.aux paper/*.log paper/*.out paper/*.blg paper/*.bbl
	rm -rf $(CONTRACTS)/out $(CONTRACTS)/cache
