#!/usr/bin/env bash
# The terminal demo: one Django-Bolt server, and the same route served three ways.
#
#   scripts/bench-demo            records it, as docs/assets/demo.cast
#
# It needs django-bolt's master branch: the server runs with event-loop reads
# on, so `/bolt/list` is Django-Bolt's best own path, `/plan/list` is the plan
# tier on the event loop, and `/native/list` is the native tier.
set -euo pipefail

export DJANGO_SETTINGS_MODULE=bench.settings BENCH_ASYNC_ORM_ON_LOOP=1
URL="http://127.0.0.1:8011"

# The pinning of the benchmark, when the machine has the CPUs for it: the
# server on four CPUs and wrk on two others. The commands on screen are the
# ones that run, apart from this.
pin_server="" pin_load=""
if [ "$(nproc)" -ge 11 ]; then pin_server="taskset -c 0-3" pin_load="taskset -c 4-5"; fi
wrk_program="$(type -P wrk)"
wrk() { ${pin_load} "${wrk_program}" "$@"; }

say() { printf '\033[38;5;245m# %s\033[0m\n' "$1"; }
run() { # type a command as a person would, then run it
    printf '\033[1;32m$\033[0m '
    for ((i = 0; i < ${#1}; i++)); do
        printf '%s' "${1:i:1}"
        sleep 0.018
    done
    printf '\n'
    eval "$1"
    printf '\n'
    sleep 0.6
}

python -c "import bench.run; bench.run.prepare_database()" > /dev/null
${pin_server} python bench/manage.py runbolt --host 127.0.0.1 --port 8011 --no-admin > /dev/null 2>&1 &
trap 'kill $! 2>/dev/null' EXIT
until curl -sf "${URL}/bolt/detail/1" > /dev/null; do sleep 0.2; done
for tier in bolt plan native; do curl -s "${URL}/${tier}/list?min_score=10" > /dev/null; done

say "One Django-Bolt server (master branch, one process). One route, declared three ways."
run "python bench/manage.py quickset check | grep list"
say "Plain Django-Bolt, with its event-loop reads:"
run "wrk -t2 -c64 -d3s '${URL}/bolt/list?min_score=10' | grep Requests/sec"
say "quickset, plan tier: the recorded SQL, in Python"
run "wrk -t2 -c64 -d3s '${URL}/plan/list?min_score=10' | grep Requests/sec"
say "quickset, native tier: the recorded SQL, in Rust"
run "wrk -t2 -c64 -d3s '${URL}/native/list?min_score=10' | grep Requests/sec"
say "The same bytes from all three:"
run "for t in bolt plan native; do curl -s \"${URL}/\$t/list\" | sha256sum; done"
sleep 1.5
