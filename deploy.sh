#!/bin/sh
set -eu

deployment_root=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
proxy_compose_file=${FUNO_COMPOSE_FILE:-/home/ubuntu/fun_o/docker-compose.yml}
health_wait_seconds=${DEPLOY_HEALTH_WAIT_SECONDS:-90}
deployment_target=${1:-}

if [ "$deployment_target" != "all" ] && [ "$deployment_target" != "api" ] && [ "$deployment_target" != "ui" ]; then
    echo "Kasutus: $0 [all|api|ui]" >&2
    exit 2
fi

cd "$deployment_root"

wait_for_healthy() {
    service_name=$1
    container_name=$2
    waited_seconds=0
    while [ "$waited_seconds" -lt "$health_wait_seconds" ]; do
        health_status=$(docker inspect --format '{{if .State.Health}}{{.State.Health.Status}}{{else}}missing{{end}}' "$container_name")
        if [ "$health_status" = "healthy" ]; then
            return 0
        fi
        if [ "$health_status" = "unhealthy" ]; then
            echo "$service_name konteineri healthcheck ebaõnnestus." >&2
            docker compose logs --tail=80 "$service_name" >&2
            return 1
        fi
        sleep 1
        waited_seconds=$((waited_seconds + 1))
    done
    echo "$service_name konteiner ei muutunud ${health_wait_seconds} sekundi jooksul terveks." >&2
    docker compose logs --tail=80 "$service_name" >&2
    return 1
}

verify_proxy_path() {
    request_path=$1
    docker compose -f "$proxy_compose_file" exec -T nginx \
        wget --no-check-certificate --header=Host:liiklus.fun-o.eu \
        --quiet --spider "https://127.0.0.1${request_path}"
}

if [ "$deployment_target" = "all" ] || [ "$deployment_target" = "api" ]; then
    echo "Ehitan hostikontrolleri ja kvantimisworkeri image'id."
    docker compose build controller quantization
    echo "Loon seiskunud kvantimisworkeri konteineri."
    docker compose --profile quantization create quantization
    echo "Uuendan hostikontrolleri."
    docker compose up --detach --no-deps controller
    echo "Ehitan API image'i."
    docker compose build api
    echo "Uuendan API konteineri."
    docker compose up --detach --no-deps api
    wait_for_healthy api liiklus-api
    verify_proxy_path /api/health
fi

if [ "$deployment_target" = "all" ] || [ "$deployment_target" = "ui" ]; then
    echo "Ehitan UI image'i."
    docker compose build ui
    echo "Uuendan UI konteineri."
    docker compose up --detach --no-deps ui
    wait_for_healthy ui liiklus-ui
    verify_proxy_path /
fi

verify_proxy_path /api/health

echo "Juurutus valmis: sihitud teenus ja avalik ahel vastavad edukalt."
