#!/usr/bin/env bash
# Dedicated Compose test service, shared by CI and local smoke runs.
set -euo pipefail

action=${1:?expected start or stop}
project=${2:?expected a unique cp-g75 project name}
state=${3:?expected an unused absolute state file}
[[ "$project" =~ ^cp-g75-[a-z0-9-]+$ && "$state" == /* ]]
root=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
compose() {
  env -i PATH="$PATH" HOME="$HOME" POSTGRES_TEST_PORT=0 POSTGRES_TEST_OWNER="$project" \
    docker compose --project-directory "$root" --project-name "$project" \
    --env-file /dev/null --profile test "$@"
}
containers() {
  docker ps -aq --filter "label=com.docker.compose.project=$project"
}
networks() {
  docker network ls -q --filter "label=com.docker.compose.project=$project"
}

case "$action" in
  start)
    [[ -z "$(containers)" && -z "$(networks)" ]] || { echo "Test project already exists" >&2; exit 1; }
    (set -o noclobber; printf '%s\n' "$project" > "$state")
    compose config --quiet
    compose up -d --wait --wait-timeout 90 postgres-test >&2
    address=$(compose port postgres-test 5432)
    [[ "$address" =~ ^127\.0\.0\.1:([0-9]+)$ && "${BASH_REMATCH[1]}" != 0 ]]
    printf '%s\n' "${BASH_REMATCH[1]}"
    ;;
  stop)
    [[ -f "$state" ]] || exit 0
    [[ "$(cat "$state")" == "$project" ]] || { echo "Test project ownership mismatch" >&2; exit 1; }
    app=$(docker ps -aq --filter "name=^/${project}-app$")
    if [[ -n "$app" ]]; then
      [[ "$app" != *$'\n'* ]]
      owner=$(docker inspect -f '{{index .Config.Labels "com.chargepilot.test-owner"}}' "$app")
      [[ "$owner" == "$project" ]] || { echo "Unexpected app; cleanup refused" >&2; exit 1; }
      docker stop -t 15 "$app" >/dev/null
      docker rm "$app" >/dev/null
    fi
    ids=$(containers)
    net=$(networks)
    if [[ -n "$ids" ]]; then
      [[ "$ids" != *$'\n'* ]]
      identity=$(docker inspect -f '{{index .Config.Labels "com.chargepilot.test-owner"}}/{{index .Config.Labels "com.docker.compose.service"}}' "$ids")
      [[ "$identity" == "$project/postgres-test" ]] || { echo "Unexpected container; cleanup refused" >&2; exit 1; }
    fi
    if [[ -n "$net" ]]; then
      [[ "$net" != *$'\n'* ]]
      identity=$(docker network inspect -f '{{.Name}}/{{index .Labels "com.docker.compose.network"}}' "$net")
      [[ "$identity" == "${project}_default/default" ]] || { echo "Unexpected network; cleanup refused" >&2; exit 1; }
    fi
    result=0
    if [[ -n "$ids" && "$(docker inspect -f '{{.State.Health.Status}}' "$ids")" == healthy ]]; then
      if count=$(docker exec -e PGPASSWORD=chargepilot_test_only "$ids" \
          psql -h 127.0.0.1 -U chargepilot_test -d chargepilot_test -tA \
          -c "SELECT count(*) FROM pg_namespace WHERE nspname ~ '^cp_test_[0-9a-f]{32}$'"); then
        printf 'Remaining test schemas before teardown: %s\n' "$count"
        [[ "$count" == 0 ]] || result=1
      else
        result=1
      fi
    fi
    compose down
    [[ -z "$(containers)" && -z "$(networks)" ]]
    image="p019-backend:$project"
    if owner=$(docker image inspect -f '{{index .Config.Labels "com.chargepilot.test-owner"}}' "$image" 2>/dev/null); then
      [[ "$owner" == "$project" ]] || { echo "Unexpected image; cleanup refused" >&2; exit 1; }
      docker image rm "$image"
    fi
    printf 'Verified teardown of %s\n' "$project"
    exit "$result"
    ;;
  *) exit 2 ;;
esac
