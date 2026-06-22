"""
app.py — Flask server: REST API + Server-Sent Events.

Endpoints:
  GET  /                       → serves frontend/index.html
  GET  /<filename>             → serves frontend static files
  GET  /api/stream             → SSE event stream (real-time updates)
  GET  /api/accounts           → list accounts (keys redacted)
  POST /api/accounts           → add account  {label, username, api_key}
  DEL  /api/accounts/<id>      → remove account
  POST /api/refresh            → trigger immediate poll of all accounts
  GET  /api/status             → server health + client count
"""
import json
import logging
import queue
import threading
import time
from pathlib import Path

from flask import Flask, Response, jsonify, request, send_from_directory, stream_with_context
from flask_cors import CORS

import store
from poller import AccountPoller

# ── Logging ────────────────────────────────────────────────────────────
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger(__name__)

# ── App setup ──────────────────────────────────────────────────────────
FRONTEND_DIR = Path(__file__).parent.parent / "frontend"
app = Flask(__name__, static_folder=None)
CORS(app, resources={r"/api/*": {"origins": "*"}})

# ── SSE client registry ───────────────────────────────────────────────
_clients: list[queue.Queue] = []
_clients_lock = threading.Lock()

# ── Cached latest data per account (for new-client catch-up) ──────────
_account_cache: dict[str, dict] = {}
_cache_lock = threading.Lock()


def broadcast(data: dict) -> None:
    """Push a JSON-serialisable dict to all connected SSE clients."""
    # Update per-account cache so new clients get current state
    if data.get("type") in ("account_update", "account_error"):
        with _cache_lock:
            _account_cache[data["account_id"]] = data

    # Distribute to all live clients
    with _clients_lock:
        dead: list[queue.Queue] = []
        for q in _clients:
            try:
                q.put_nowait(data)
            except queue.Full:
                dead.append(q)
        for q in dead:
            _clients.remove(q)


# ── Start background poller ────────────────────────────────────────────
poller = AccountPoller(broadcast)
poller.start()


# ── Frontend static file serving ───────────────────────────────────────
@app.route("/")
def index():
    return send_from_directory(FRONTEND_DIR, "index.html")


@app.route("/<path:filename>")
def static_files(filename: str):
    return send_from_directory(FRONTEND_DIR, filename)


# ── SSE endpoint ───────────────────────────────────────────────────────
@app.route("/api/stream")
def stream():
    def generate():
        q: queue.Queue = queue.Queue(maxsize=200)
        with _clients_lock:
            _clients.append(q)

        # Replay cached account states so the client sees data immediately
        with _cache_lock:
            for cached in _account_cache.values():
                yield f"data: {json.dumps(cached)}\n\n"

        try:
            while True:
                try:
                    msg = q.get(timeout=18)
                    yield f"data: {json.dumps(msg)}\n\n"
                except queue.Empty:
                    # Keepalive so the browser doesn't time out
                    yield "event: keepalive\ndata: {}\n\n"
        except GeneratorExit:
            pass
        finally:
            with _clients_lock:
                if q in _clients:
                    _clients.remove(q)

    resp = Response(stream_with_context(generate()), mimetype="text/event-stream")
    resp.headers["Cache-Control"] = "no-cache"
    resp.headers["X-Accel-Buffering"] = "no"
    resp.headers["Connection"] = "keep-alive"
    return resp


# ── Account REST API ───────────────────────────────────────────────────
@app.route("/api/accounts", methods=["GET"])
def get_accounts():
    accounts = store.load_accounts()
    # Redact API keys for the listing
    safe = [{"id": a["id"], "label": a["label"], "username": a["username"]} for a in accounts]
    return jsonify(safe)


@app.route("/api/accounts", methods=["POST"])
def add_account():
    body = request.get_json(silent=True) or {}
    label   = (body.get("label")   or "").strip()
    username = (body.get("username") or "").strip()
    api_key  = (body.get("api_key")  or "").strip()

    if not label or not username or not api_key:
        return jsonify({"error": "label, username, and api_key are required"}), 400

    account = store.add_account(label, username, api_key)
    # Trigger an immediate poll for the new account
    poller.poll_account_now(account)
    return jsonify({"id": account["id"], "label": account["label"], "username": account["username"]}), 201


@app.route("/api/accounts/<account_id>", methods=["DELETE"])
def delete_account(account_id: str):
    store.remove_account(account_id)
    with _cache_lock:
        _account_cache.pop(account_id, None)
    broadcast({"type": "account_removed", "account_id": account_id})
    return jsonify({"ok": True})


@app.route("/api/refresh", methods=["POST"])
def refresh():
    """Trigger an immediate poll of all accounts."""
    poller.poll_all_now()
    return jsonify({"ok": True, "triggered_at": time.time()})


@app.route("/api/status", methods=["GET"])
def status():
    with _clients_lock:
        client_count = len(_clients)
    return jsonify({
        "ok": True,
        "connected_clients": client_count,
        "accounts": len(store.load_accounts()),
        "server_time": time.time(),
    })


# ── Entry point ────────────────────────────────────────────────────────
if __name__ == "__main__":
    logger.info("Starting Kaggle Manager on http://localhost:5000")
    app.run(host="0.0.0.0", port=5000, threaded=True, debug=False, use_reloader=False)
