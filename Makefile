# AI/人 统一命令入口。变量可覆盖：make servo-web PORT=/dev/cu.usbmodemXXX HTTP_PORT=8080
PY313 ?= python3.13
PYGEN ?= python3
SERVO_DIR := tools/servo-web
SERVO_PY := $(SERVO_DIR)/.venv/bin/python
IDS ?= 20-24,30-34,10-14
HTTP_PORT ?= 8080
PORT ?=

.PHONY: smoke test-studio test-servo test-training-studio servo-web studio-dev venv-servo

venv-servo:
	$(PYGEN) -m venv $(SERVO_DIR)/.venv
	$(SERVO_PY) -m pip install -q -r $(SERVO_DIR)/requirements-test.txt

test-servo:
	@test -x $(SERVO_PY) || $(MAKE) venv-servo
	cd $(SERVO_DIR) && $(abspath $(SERVO_PY)) selftest.py
	cd $(SERVO_DIR) && $(abspath $(SERVO_PY)) -m pytest -q test_sim.py

test-studio:
	cd software/studio && $(PY313) -I run_tests.py

test-training-studio:
	cd software/training-studio && $(PYGEN) -m unittest discover -s tests

smoke:
	bash tools/smoke.sh

servo-web:
	@test -x $(SERVO_PY) || $(MAKE) venv-servo
	cd $(SERVO_DIR) && $(abspath $(SERVO_PY)) server.py --ids $(IDS) --http-port $(HTTP_PORT) $(if $(PORT),--port $(PORT),--fake)

studio-dev:
	cd software/studio && nohup $(PY313) -I dev/fake_robotd.py --fixture tests/fixtures/now-20261018.jsonl --net-mode hotspot --net-state-file ./state-dev/net.json > ./logs-dev-fake.log 2>&1 &
	cd software/studio && $(PY313) -I run.py --listen 127.0.0.1:18080 --robotd tcp:127.0.0.1:17001 --configd tcp:127.0.0.1:17002 --net-state ./state-dev/net.json --dev-autologin --state-dir ./state-dev --log-dir ./logs-dev
