# Policy Trace
IMAGE ?= policy-trace
TAG ?= dev
CHART := helmcharts/policy-trace

.PHONY: serve test docker-build docker-run helm-lint helm-template

serve:            ## run locally on 127.0.0.1 (no sign-in)
	uv run python -m policy_viewer

test:             ## tests; set POLICY_XML / POLICY_JSON / POLICY_PDF for the policy tests
	uv run pytest -q

docker-build:     ## build the Chainguard image
	docker build -t $(IMAGE):$(TAG) .

docker-run:       ## run the image with sign-in settings from .env
	docker run --rm -p 8080:8080 --env-file .env $(IMAGE):$(TAG)

helm-lint:
	helm lint $(CHART)

helm-template:    ## render the chart with placeholder values
	helm template policy-trace $(CHART) --set image.repository=example.azurecr.io/policy-trace --set image.tag=$(TAG)
