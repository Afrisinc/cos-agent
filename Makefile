IMAGE ?= ghcr.io/afrisinc/cos-agent
TAG   ?= dev
PY    ?= .venv/bin/python

.PHONY: install lint format typecheck test check run chat brief image push manifests

install:            ## create venv and install with dev extras
	python3 -m venv .venv && .venv/bin/pip install -e '.[dev,k8s,openai]'

lint:
	$(PY) -m ruff check src tests

format:
	$(PY) -m ruff format src tests && $(PY) -m ruff check --fix src tests

typecheck:
	$(PY) -m mypy

test:
	$(PY) -m pytest -q

check: lint typecheck test   ## everything CI runs

run:
	$(PY) -m cos_agent serve --port 8080

chat:
	$(PY) -m cos_agent chat

brief:
	$(PY) -m cos_agent job morning-brief --dry-run

image:
	docker build -t $(IMAGE):$(TAG) .

push:
	docker push $(IMAGE):$(TAG)

manifests:          ## render the prod overlay
	kubectl kustomize deploy/k8s/overlays/prod
