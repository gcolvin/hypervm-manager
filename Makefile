# hypervm-manager: a node manager built on hypervm.  See README.md.
#
#   make test         run the tests (needs eth-account and ecdsa: pip install -r requirements.txt)
#   make run          start the node with ./config.json (copy config.example.json first)
#   make aim          start the reference AIM on port 4000
#
# The /vm tests need hypervm built; HYPERVM_DIR is the directory with its
# programs (default ../hypervm/build: a checkout beside this one, after make).

HYPERVM_DIR ?= ../hypervm/build
export HYPERVM_DIR

.PHONY: test run aim

test:
	python3 -m unittest discover -s manager/tests -t .

run:
	python3 -m manager --config config.json

aim:
	python3 aim/reference_aim.py 4000
