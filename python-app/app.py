import logging
import os
import socket
import time
from concurrent.futures import ThreadPoolExecutor

import requests
from flask import Flask, jsonify, request

VERSION = "2.0"
MAX_SECONDS = 15

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("app")
app = Flask(__name__)

@app.get("/api/message")
def message():
        return jsonify(message="Hello from Python 2.0!", application="Kubernetes homework")

@app.get("/api/info")
def info():
    return jsonify(hostname=socket.gethostname(), version=VERSION)


@app.get("/api/compute")
def compute():
    try:
        seconds = float(request.args.get("seconds", "1"))
    except ValueError:
        return jsonify(error="seconds must be a number"), 400
    if not 0 <= seconds <= MAX_SECONDS:
        seconds = MAX_SECONDS if seconds > MAX_SECONDS else 0

    start = time.perf_counter()
    result = largest_prime(start + seconds)
    return jsonify(
        hostname=socket.gethostname(),
        execution_time=round(time.perf_counter() - start, 2),
        calculation="prime numbers",
        result=result,
    )


@app.get("/health")
def health():
    return jsonify(status="ok")

def largest_prime(deadline):
    """Search for primes until the deadline and return the largest one found."""
    largest = 2
    candidate = 3
    while time.perf_counter() < deadline:
        if all(candidate % d for d in range(3, int(candidate**0.5) + 1, 2)):
            largest = candidate
        candidate += 2
    return largest

def send_request(url, duration):
    try:
        response = requests.get(url, params={"seconds": duration}, timeout=duration + 30)
        response.raise_for_status()
        data = response.json()
        log.info("OK host=%s time=%ss", data["hostname"], data["execution_time"])
    except requests.RequestException as error:
        log.error("Request failed: %s", error)


def run_load_generator():
    url = os.environ["BACKEND_URL"] + "/api/compute"
    interval = float(os.environ["REQUEST_INTERVAL"])
    duration = float(os.environ["COMPUTE_DURATION"])
    concurrent = int(os.environ["CONCURRENT_REQUESTS"])
    log.info(
        "Load generator started: url=%s interval=%ss duration=%ss concurrent=%s",
        url, interval, duration, concurrent,
    )
    with ThreadPoolExecutor(max_workers=concurrent) as pool:
        while True:
            list(pool.map(lambda _: send_request(url, duration), range(concurrent)))
            time.sleep(interval)

if __name__ == "__main__":
    mode = os.environ.get("APP_MODE", "server")
    if mode == "server":
        app.run(host="0.0.0.0", port=5000, threaded=True)
    elif mode == "load-generator":
        run_load_generator()
    else:
        raise SystemExit(f"Unknown APP_MODE: {mode}")
