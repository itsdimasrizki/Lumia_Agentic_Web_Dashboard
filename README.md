# Hermes Workspace (`Hermes-AI`)

> **A quiet, self-hosted command center for multi-agent AI teams, Obsidian memory, lazy MCP integrations, and VPS operations.**

Built with **Next.js 15 (App Router + TypeScript)** and a lightweight **FastAPI Bridge (`bridge/`)**, designed for solo builders running [Hermes Agent](https://github.com/NousResearch/hermes-agent) on a resource-constrained Linux VPS.

---

## Screenshots

| Chat Workspace & Artifact Panel | Office & Live Activity |
| :---: | :---: |
| ![Workspace Chat](docs/screenshots/workspace.png) | ![Virtual Office](docs/screenshots/office.png) |

| Team & Skill Studio | System, Auto-Discovered MCP & VPS Health |
| :---: | :---: |
| ![Team and Skills](docs/screenshots/team-skills.png) | ![System and MCP](docs/screenshots/system-mcp.png) |

---

## Key Features

- **Focused Multi-Agent Chat Hub:**
  - Full-bleed conversation layout with collapsible Contacts/Groups sidebar (`@Lead` router + direct agent DMs).
  - Session creation, inline renaming, and deletion, plus `Shift+Enter` multiline composer, drag-and-drop / clipboard paste attachments, reply quoting, prompt editing, live backend status, and mid-stream cancel.
  - **Claude-Style Side Preview & Export Panel:** Open any code block, HTML/SVG output, or pending confirmation in a split right panel with **Live HTML Preview**, **Code/Edit**, **Download**, **Export to Google Docs/Sheets**, and **Push to GitHub**.
- **Office & Activity:** Real-time 2.5D Virtual Office floorplan and live activity stream separated cleanly into its own view.
- **Team & Skill Studio:**
  - Create/edit agents synced to `ui-teams.json` and `SOUL.md`, with drag-and-drop / `Ctrl+V` avatar upload, model selection, and searchable **Default Skills** checklist (auto-enables selected skills).
  - Install skills via `.zip` upload, **GitHub repo URL**, or **`npx skills add`** command, plus toggle and delete controls.
- **Dual Memory Explorer:** Browse and edit your Obsidian Vault (`Calendar` & `Tree`) alongside a real-time **`~/.hermes` VPS directory** viewer.
- **API, 9Router & Token Usage:** Monitor per-agent and per-provider token burn (with `state.db` fallback), live model discovery (including local `9Router`), and edit `~/.hermes/.env` safely.
- **System & Auto-Discovered MCP:** Auto-discovers `mcp_servers` in `config.yaml`, OAuth skills (`required_credential_files`), `mcp-tokens/`, `agent-hooks/`, and `gh` CLI—plus 1-click MCP presets (`Filesystem`, `Fetch`, `Playwright`, `GitHub`, `Brave Search`) and `mcpServers` JSON auto-parse.

---

## Architecture

```text
Browser (Next.js App Router)
   │
   ▼  /api/*  (Server-side BFF Proxy: adds X-Bridge-Secret)
FastAPI Bridge (bridge/main.py @ 127.0.0.1:8787)
   ├── ~/.hermes/            (config.yaml, ui-teams.json, skills/, state.db)
   ├── ~/obsidian-vault/     (Markdown notes & attachments)
   ├── Hermes Gateway        (127.0.0.1:8642 SSE streaming)
   └── 9Router (optional)    (127.0.0.1:20128/v1)
```

---

## Quick Start

### 1. Clone the repository

```bash
git clone https://github.com/itsdimasrizki/Hermes-AI.git
cd Hermes-AI
```

### 2. Setup the Backend Bridge (`bridge/`)

```bash
cd bridge
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

Copy the environment template to your Hermes home directory (default `~/.hermes/.env`) and fill in your secrets:

```bash
cp .env.template ~/.hermes/.env
# Edit ~/.hermes/.env -> set BRIDGE_SECRET, API_SERVER_KEY, OBSIDIAN_VAULT_PATH, etc.
```

Start the bridge locally:

```bash
HERMES_HOME=~/.hermes uvicorn main:app --host 127.0.0.1 --port 8787
```

### 3. Setup the Frontend (Next.js)

In the repository root:

```bash
cp .env.example .env.local
```

Edit `.env.local`:

```env
HERMES_BRIDGE_URL=http://127.0.0.1:8787
HERMES_BRIDGE_SECRET=your-bridge-secret-matching-~/.hermes/.env
```

Install dependencies and run:

```bash
npm install
npm run dev
```

Open **`http://localhost:3000`**.

---

## Production Deployment (VPS + Vercel)

- **VPS:** Run `bridge/` as a `systemd` user service bound to `127.0.0.1:8787` and expose it securely via **Tailscale Funnel** (HTTPS) or a reverse proxy.
- **Vercel:** Deploy the Next.js root and configure `HERMES_BRIDGE_URL` + `HERMES_BRIDGE_SECRET` in **Vercel Environment Variables** (server-side only—never prefix with `NEXT_PUBLIC_`).

---

## Security & Testing

- **Bridge Auth:** Every `/api/*` route (except `/api/mcp/oauth/callback`) enforces `X-Bridge-Secret`.
- **Concurrency & Safety:** Critical file writes use atomic temp-file replacement with `ETag` / `If-Match` checks and secret redaction.
- **Run Tests:**

```bash
# Frontend type-check & build
npm run build

# Backend bridge unit tests
cd bridge && .venv/bin/python -m unittest discover -s tests
```
