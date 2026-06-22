# Kaggle Manager 🧑‍💻

A lightweight **multi-account Kaggle dashboard** that lets you monitor GPU/TPU quota, track kernel run statuses, and manage multiple Kaggle accounts from a single, real-time web UI.

---

## Features

- **Multi-account support** — Add, remove, and switch between any number of Kaggle accounts.
- **Live GPU / TPU quota** — Remaining weekly GPU and TPU hours updated automatically.
- **Kernel status tracking** — See the latest run status of all your notebooks at a glance.
- **Real-time updates** — Server-Sent Events (SSE) push changes to the browser without polling.
- **Zero build step** — Pure HTML/CSS/JS frontend served directly by Flask; no Node.js required.

---

## Project Structure

```
kaggle-manager/
├── backend/
│   ├── app.py            # Flask server — REST API & SSE endpoint
│   ├── kaggle_client.py  # Thread-safe Kaggle API wrapper
│   ├── poller.py         # Background thread that polls all accounts
│   ├── quota_scraper.py  # GPU/TPU quota fetcher
│   ├── store.py          # JSON-backed account persistence
│   ├── test_api.py       # Quick smoke tests
│   └── requirements.txt  # Python dependencies
├── frontend/
│   ├── index.html        # Single-page app shell
│   ├── app.js            # UI logic & SSE client
│   └── style.css         # Styling
└── start.bat             # One-click launcher for Windows
```

---

## Quick Start

### Requirements

- Python 3.10 or newer
- pip

### 1. Clone the repo

```bash
git clone https://github.com/heniath/kaggle-manager.git
cd kaggle-manager
```

### 2. Install dependencies

```bash
pip install -r backend/requirements.txt
```

### 3. Run

**Windows (double-click):**
```
start.bat
```

**Any platform:**
```bash
cd backend
python app.py
```

Then open [http://localhost:5000](http://localhost:5000) in your browser.

---

## Adding an Account

1. Click **Add Account** in the UI.
2. Enter a display label, your Kaggle username, and your [Kaggle API key](https://www.kaggle.com/settings/account).
3. The dashboard will immediately poll the new account and show its quota and kernels.

---

## API Reference

| Method | Endpoint | Description |
|--------|----------|-------------|
| `GET` | `/api/accounts` | List accounts (keys redacted) |
| `POST` | `/api/accounts` | Add an account `{label, username, api_key}` |
| `DELETE` | `/api/accounts/<id>` | Remove an account |
| `POST` | `/api/refresh` | Trigger an immediate poll of all accounts |
| `GET` | `/api/stream` | SSE stream of live account updates |
| `GET` | `/api/status` | Server health & connected-client count |

---

## Security Notes

> **`backend/accounts.json` is excluded from version control** (see `.gitignore`).  
> It stores API keys in plain text on disk — never commit it to a public repository.

---

## License

MIT
