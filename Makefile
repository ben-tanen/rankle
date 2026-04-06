.PHONY: run deploy docker-build docker-run

# local dev with 1password secret injection
run:
	op run --env-file=.env -- uv run uvicorn app.main:app --reload --port 8787

# docker
docker-build:
	docker build -t rankle .

docker-run: docker-build
	docker run --rm -p 8787:8787 --env-file <(op run --env-file=.env -- env | grep RANKLE_) rankle

# fly.io
deploy:
	fly deploy

secrets:
	fly secrets set RANKLE_PASSWORD=$$(op read "op://Private/7mjtkhs5hjxgf4xfunjpu3djn4/password") \
		RANKLE_SECRET_KEY=$$(op read "op://Private/7mjtkhs5hjxgf4xfunjpu3djn4/secret-key")
