#!/usr/bin/env bash
# 改完代码的自证入口：不接任何硬件。CI 与 make smoke 共用。
set -uo pipefail
cd "$(dirname "$0")/.." || exit 1
PY313="$(command -v python3.13 || true)"
PYGEN="$(command -v python3.13 || command -v python3.14 || command -v python3.12 || command -v python3)"
fail=0

echo "== servo-web: selftest + sim_bus =="
if [ ! -x tools/servo-web/.venv/bin/python ]; then
  "$PYGEN" -m venv tools/servo-web/.venv &&
  tools/servo-web/.venv/bin/python -m pip install -q -r tools/servo-web/requirements-test.txt || fail=1
fi
if [ -x tools/servo-web/.venv/bin/python ]; then
  (cd tools/servo-web && "$OLDPWD/tools/servo-web/.venv/bin/python" selftest.py) || fail=1
  (cd tools/servo-web && "$OLDPWD/tools/servo-web/.venv/bin/python" -m pytest -q test_sim.py) || fail=1
else
  echo "SKIP: venv 建不起来"; fail=1
fi

echo "== training-studio: unittest =="
(cd software/training-studio && "$PYGEN" -m unittest discover -s tests 2>&1 | tail -3) || fail=1

echo "== studio: run_tests =="
if [ -n "$PY313" ]; then
  (cd software/studio && "$PY313" -I run_tests.py 2>&1 | tail -3) || fail=1
else
  echo "SKIP: 需要 python3.13（与板子同版本），本机没有"
fi

[ "$fail" = 0 ] && echo "SMOKE OK" || echo "SMOKE FAIL"
exit "$fail"
