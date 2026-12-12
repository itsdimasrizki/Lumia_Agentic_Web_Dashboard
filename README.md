<p align="center">
  <img src="public/logo-light.png" alt="Lumia Logo" width="84" /> 
  <img src="public/logo-dark.png" alt="Lumia Logo" width="84" />
</p>

<h1 align="center">Lumia — Agentic Web Dashboard</h1>

<p align="center">
  <strong>One Companion. Endless Possibilities.</strong><br/>
  A quiet, self-hosted command center for multi-agent AI teams, Obsidian memory, lazy MCP integrations, and Linux VPS operations — powered by <a href="https://github.com/NousResearch/hermes-agent">Hermes Agent</a>.
</p>

---

## Screenshots Light

| Chat Workspace & Artifact Panel | Office & Live Activity |
| :---: | :---: |
| ![Workspace Chat](docs/screenshots/light/workspace_light.png) | ![Virtual Office](docs/screenshots/light/office_light.png) |

| Team & Skill Studio | System, Auto-Discovered MCP & VPS Health |
| :---: | :---: |
| ![Team and Skills](docs/screenshots/light/team-skills_light.png) | ![System and MCP](docs/screenshots/light/system-mcp_light.png) |

## Screenshots Dark

| Chat Workspace & Artifact Panel | Office & Live Activity |
| :---: | :---: |
| ![Workspace Chat](docs/screenshots/dark/workspace_dark.png) | ![Virtual Office](docs/screenshots/dark/office_dark.png) |

| Team & Skill Studio | System, Auto-Discovered MCP & VPS Health |
| :---: | :---: |
| ![Team and Skills](docs/screenshots/dark/team-skills_dark.png) | ![System and MCP](docs/screenshots/dark/system-mcp_dark.png) |
---

## Key Features

- **Lumia Brand Identity & Light/Dark Mode:**
  - Seamless Light & Dark themes with automatic logo switching (`public/logo-light.png` / `public/logo-dark.png`) and dynamic browser tab titles (`Lumia - <Session>` / `Lumia - <Page>`).
  - URL state persistence (`?page=...` & `?session=...`) so refreshing keeps your current page or opens a specific session directly.
- **Focused Multi-Agent Chat Hub:**
  - Full-bleed conversation layout with collapsible Contacts/Groups sidebar (`@Lead` router + direct agent DMs) and warm random greetings on New Chat.
  - Session creation, inline renaming, and deletion, plus `Shift+Enter` multiline composer, drag-and-drop / clipboard paste attachments, reply quoting, prompt editing, markdown + code copy, live backend status, and mid-stream cancel.
  - **Claude-Style Side Preview & Export Panel:** Open any code block, HTML/SVG output, or pending confirmation in a split right panel with **Live HTML Preview**, **Code/Edit**, **Download**, **Export to Google Docs/Sheets**, and **Push to GitHub**.
- **Office & Activity:** Real-time 2.5D Virtual Office floorplan and live activity stream separated cleanly into its own view.
- **Team & Skill Studio:**
  - Create/edit agents synced to `ui-teams.json` and `SOUL.md`, with drag-and-drop / `Ctrl+V` avatar upload, model selection, and searchable **Default Skills** checklist (auto-enables selected skills).
  - Install skills via `.zip` upload, **GitHub repo URL**, or **`npx skills add`** command, plus toggle and delete controls.
- **Dual Memory Explorer:** Browse and edit your Obsidian Vault (`Calendar` & `Tree`) alongside a real-time **`.hermes` VPS directory** viewer.
- **API, 9Router & Cost History:**
  - Monitor per-agent and per-provider token burn (with `state.db` fallback), live model discovery (including local `9Router`), and edit `~/.hermes/.env` safely.
  - **Interval Total Cost (`7H` / `30H` / `90H` / `1 Thn`)** with clickable breakdown by API/Provider and Model.
- **System, Auto-Discovered MCP & Automation:**
  - Auto-discovers `mcp_servers` in `config.yaml`, OAuth skills (`required_credential_files`), `mcp-tokens/`, `agent-hooks/`, and `gh` CLI—plus 1-click MCP presets and `mcpServers` JSON auto-parse.
  - Includes `bridge/repo_cleanup.py` (archives idle cloned repo context to Obsidian `02-Projects/` before cleanup) and `bridge/daily_capture_guard.py` (skips empty daily notes).

---

## Architecture

```text
Browser (Next.js App Router — Lumia UI)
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
git clone https://github.com/itsdimasrizki/Lumina_Agentic_Web_Dashboard.git
cd Lumina_Agentic_Web_Dashboard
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
