#!/usr/bin/env bash
# Run from the checkout. Only build the shared API/worker/migrate image.
set -euo pipefail
cd "$(git rev-parse --show-toplevel)"
tag="dtk-research:$(git rev-parse --short=12 HEAD)"
docker buildx version >/dev/null
git archive --format=tar HEAD .dockerignore docker/Dockerfile docker/entrypoint.sh \
    pyproject.toml uv.lock src web |
    docker buildx build --platform linux/amd64 --load --tag "$tag" --file docker/Dockerfile -
test "$(docker image inspect --format '{{.Os}}/{{.Architecture}}' "$tag")" = linux/amd64
docker run --rm --network none --entrypoint python "$tag" -c \
    'from dtk.db.migrate import head_revision; assert head_revision() == "0018"'
printf 'DTK_RESEARCH_IMAGE=%s\n' "$tag"
