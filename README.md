# ChatGenius-AI

**ChatGenius-AI** is a full-stack AI chatbot platform that combines local and cloud AI providers with document intelligence, retrieval-augmented generation (RAG), knowledge graphs, deep research, and more.

It consists of a **Python Flask backend** (port 5000) and a **React + Vite frontend** (port 5173).

## 🚀 Features

- **AI chat** — Conversations with streaming (SSE) responses, conversation history, and message management
- **Hybrid AI router** — Ollama (local) and Gemini (cloud) providers with automatic failover and per-model quota fallback
- **Document intelligence** — Upload PDF/DOCX/TXT/CSV files (max 10 MB), classify, summarize, compare, extract entities and relationships
- **Knowledge bases** — RAG over your documents with hybrid search (vector + keyword + graph reasoning) and cross-encoder re-ranking
- **Knowledge graph** — Visualize entities and relationships extracted from your documents
- **Deep research** — Grounded web research with cited results
- **Multi-Agent workflows & Agent Core** — Autonomous task execution, checkpoints, tool chaining, reflection, and human-in-the-loop approvals

- **Live data fallbacks** — Keyless weather (Open-Meteo) and news headlines when grounding is unavailable
- **Voice input** — Speech-to-text in the chat UI
- **Image generation** — Stability AI text-to-image (optional, requires API key)
- **PDF report generation** — Export chat/document intelligence reports to PDF
- **User management** — Registration, login, JWT authentication, revocable sessions, user memory and settings
- **Security** — Uploads stored outside the public web root, rate limiting, CORS, JWT blocklist

## 🛠 Tech Stack

| Layer | Technology |
|-------|------------|
| Backend | Python 3, Flask 3, Flask-SQLAlchemy, Flask-Migrate, Flask-JWT-Extended, Flask-Limiter |
| Database | MySQL |
| AI / ML | Ollama (local), google-genai (Gemini), sentence-transformers, cross-encoder re-ranking, faster-whisper |
| Document processing | pypdf, python-docx, reportlab |
| Frontend | React 19, Vite, Tailwind CSS, React Router, Axios |
| UI extras | Lucide React, XYFlow, React Markdown, react-syntax-highlighter, react-hot-toast |

## 📁 Project Structure

```
ChatGenius-AI/
├── backend/                  # Flask API server
│   ├── app/
│   │   ├── agents/           # AI routing, multi-agent workflows, query classification
│   │   ├── models/           # SQLAlchemy models (users, conversations, documents, knowledge bases, graph, etc.)
│   │   ├── routes/           # REST API blueprints (auth, chat, documents, knowledge, research, voice, uploads, agent tasks, ...)
│   │   └── services/         # Business logic (chat, documents, embeddings, RAG, graph, research, weather, news, reports)
│   ├── migrations/           # Alembic database migrations
│   ├── private_uploads/      # User-uploaded files (outside web root, gitignored)
│   ├── private_reports/      # Generated PDF reports (gitignored)
│   ├── uploads/              # Local uploads (gitignored)
│   ├── venv/                 # Python virtual environment (gitignored)
│   ├── .env                  # Backend environment variables (gitignored)
│   ├── .env.example          # Example environment variables
│   ├── config.py             # Application configuration
│   ├── extensions.py         # Flask extensions (db, migrate, jwt, limiter)
│   ├── requirements.txt      # Python dependencies
│   ├── run.py                # Application entry point
│   └── seed_models.py        # Seeds default AI models into the database
├── docs/                     # Project documentation
├── frontend/                 # React Vite SPA
│   ├── src/
│   │   ├── components/       # Chat, intelligence, knowledge, layout, sidebar components
│   │   ├── pages/            # Route pages
│   │   ├── services/         # API service layer
│   │   ├── hooks/            # Custom React hooks
│   │   └── context/          # React context providers
│   ├── dist/                 # Production build (gitignored)
│   ├── node_modules/         # npm dependencies (gitignored)
│   ├── .env                  # Frontend environment variables (gitignored)
│   ├── index.html
│   ├── package.json
│   └── vite.config.js
├── .gitignore
└── README.md
```

## 📋 Prerequisites

- **Python 3.10+** (with `pip` and `venv`)
- **Node.js 18+** and **npm**
- **MySQL 8+** server (create a database named `chatgenius_ai` or configure `DB_NAME` in `.env`)
- **Ollama** (optional but recommended for local AI): https://ollama.com — pull a model such as `ollama pull llama3.2`
- **Gemini API key** (optional, for cloud AI): https://aistudio.google.com/apikey
- **Stability AI API key** (optional, for image generation): https://platform.stability.ai/

## ⚙️ Backend Setup

1. Navigate to the backend directory:

```bash
cd backend
```

2. Copy the example environment file and fill in your values:

```bash
copy .env.example .env   # Windows
# or on Linux/macOS:
cp .env.example .env
```

Edit `.env` and set at minimum:
- `SECRET_KEY` and `JWT_SECRET_KEY` — long random strings
- `DB_USER`, `DB_PASSWORD`, `DB_NAME`, `DB_HOST`, `DB_PORT` — MySQL credentials
- `GEMINI_API_KEY` — if you want to use Gemini (otherwise Ollama is used)
- `STABILITY_API_KEY` — if you want image generation

3. Create and activate a virtual environment:

```bash
py -m venv venv          # Windows
venv\Scripts\activate    # Windows
# or on Linux/macOS:
python3 -m venv venv
source venv/bin/activate
```

4. Install Python dependencies:

```bash
pip install -r requirements.txt
```

5. Initialize the database (run migrations):

```bash
flask db upgrade
```

> If `flask` is not recognized, ensure your virtual environment is activated. The `FLASK_APP` is inferred from `run.py`.

6. Seed the default AI models:

```bash
python seed_models.py
```

7. Run the backend:

```bash
python run.py
```

The API will be available at `http://127.0.0.1:5000`.  
Health check: `GET http://127.0.0.1:5000/api/health`

## 💻 Frontend Setup

1. Navigate to the frontend directory:

```bash
cd frontend
```

2. Install dependencies:

```bash
npm install
```

3. Create a `.env` file if needed (the app calls `http://127.0.0.1:5000` by default):

```bash
# frontend/.env (optional)
VITE_API_URL=http://127.0.0.1:5000
```

4. Start the development server:

```bash
npm run dev
```

The frontend will be available at `http://localhost:5173`.

## 🌐 Environment Variables

### Backend (`backend/.env`)

| Variable | Default | Description |
|----------|---------|-------------|
| `SECRET_KEY` | — | Flask secret key (required) |
| `JWT_SECRET_KEY` | — | JWT signing key (required) |
| `DB_HOST` | `localhost` | MySQL host |
| `DB_PORT` | `3306` | MySQL port |
| `DB_NAME` | `chatgenius_ai` | MySQL database name |
| `DB_USER` | `root` | MySQL user |
| `DB_PASSWORD` | `` | MySQL password |
| `FRONTEND_URL` | `http://localhost:5173` | CORS origin |
| `DEFAULT_AI_PROVIDER` | `gemini` | `gemini`, `ollama`, or `auto` |
| `GEMINI_API_KEY` | — | Gemini API key |
| `GEMINI_ENABLED` | `false` | Enable Gemini provider |
| `GEMINI_MODEL` | `gemini-3.5-flash-lite` | Default Gemini model |
| `OLLAMA_HOST` | `http://127.0.0.1:11434` | Ollama server URL |
| `OLLAMA_DEFAULT_CHAT_MODEL` | `gemma4:e4b` | Default Ollama chat model |
| `OLLAMA_DEFAULT_CODE_MODEL` | `gemma4:e4b` | Default Ollama code model |
| `OLLAMA_DEFAULT_IMAGE_MODEL` | `llava:7b` | Default Ollama image model |
| `OLLAMA_ENABLED` | `true` | Enable Ollama provider |
| `AI_FALLBACK_ENABLED` | `true` | Fallback between providers |
| `AGENT_MAX_LOOP_ITERATIONS` | `5` | Maximum execute/observe/reflect rounds per agent turn |
| `AGENT_MAX_LOOP_TOOL_CALLS` | `10` | Maximum tool executions across all loop iterations |
| `AGENT_MAX_REPLANS` | `2` | Maximum follow-up plans per agent turn |
| `AGENT_LOOP_STALL_LIMIT` | `2` | Stop after this many iterations with no successful tool result |
| `AGENT_LOOP_TIME_BUDGET_MS` | `0` | Wall-clock budget for the execution loop (`0` = unlimited) |
| `AGENT_LOOP_REPLAN_ON_FAILURE` | `true` | Allow replanning after failed/aborted iterations |
| `AGENT_AUTO_RETRY_TRANSIENT` | `true` | Retry a transient tool failure once (timeouts, 429/503, connection errors) |
| `AGENT_TOOL_RETRY_BACKOFF_MS` | `250` | Base delay between tool retry attempts |
| `AGENT_TOOL_RETRY_BACKOFF_MAX_MS` | `2000` | Maximum backoff delay between tool retry attempts |
| `AGENT_OBSERVATION_MAX_FACTS` | `5` | Maximum extracted facts per observation |
| `AGENT_OBSERVATION_SUMMARY_CHARS` | `500` | Maximum summary length for an observation |
| `AGENT_REFLECTION_RETRY_TRANSIENT` | `false` | Return `continue` for transient failures instead of `abort` |
| `AGENT_REFLECTION_PARTIAL_VERDICT` | `complete` | Verdict when required steps fail but partial results exist |
| `AGENT_REFLECTION_MAX_RECOMMENDATIONS` | `5` | Maximum reflection recommendations |
| `AGENT_REFLECTION_COUNT_SKIPPED` | `true` | Count skipped dependent steps as failures |
| `AGENT_MODEL_REFLECTION_ENABLED` | `false` | Let the model judge observations; the deterministic verdict is used if the model fails |
| `AGENT_HUMAN_APPROVAL_ENABLED` | `true` | Ask the user to approve confirmation-gated (write) tools |
| `AGENT_APPROVAL_TIMEOUT_SECONDS` | `120` | Pending approval lifetime; a timeout is a denial |
| `AGENT_MAX_SELECTED_TOOLS` | `4` | Maximum autonomous tool schemas exposed to the model per step |
| `AGENT_TOOL_SELECTION_FALLBACK` | `true` | Expose all autonomous tools when no keyword/pattern matches |
| `AGENT_TOOL_CHAINING_ENABLED` | `true` | Allow `{{step_id.path}}` output references in chained tool steps/calls |
| `AGENT_TASK_PERSISTENCE_ENABLED` | `true` | Persist agent tasks and execution-loop checkpoints |
| `AGENT_CHECKPOINT_RECOVERY_ENABLED` | `true` | Allow listing/resuming tasks from checkpoints |
| `AGENT_TASK_MAX_CHECKPOINTS` | `100` | Maximum checkpoints retained per task |
| `AGENT_TASK_STALE_SECONDS` | `300` | Age after which an unfinished running task is marked interrupted |

| `AI_REQUEST_TIMEOUT` | `180` | AI request timeout (seconds) |
| `RERANKER_ENABLED` | `true` | Local cross-encoder re-ranking |
| `RERANKER_MODEL` | `cross-encoder/ms-marco-MiniLM-L-6-v2` | Re-ranking model |
| `WEATHER_FALLBACK_ENABLED` | `true` | Enable Open-Meteo weather fallback |
| `NEWS_FALLBACK_ENABLED` | `true` | Enable news headline fallback |
| `STABILITY_API_KEY` | — | Stability AI image generation key |
| `MAX_UPLOAD_BYTES` | `10485760` | Max upload size (10 MB) |
| `RATE_LIMIT_DAILY` | `10000 per day` | Global daily rate limit |
| `RATE_LIMIT_HOURLY` | `1000 per hour` | Global hourly rate limit |
| `RATE_LIMIT_STORAGE_URL` | app database | Rate-limit storage URI (`redis://…`, or a database URL); defaults to the built-in SQLAlchemy backend on the app database |
| `AGENT_MAX_LOOP_ITERATIONS` | `5` | Maximum execute/observe/reflect rounds per agent turn |
| `AGENT_MAX_LOOP_TOOL_CALLS` | `10` | Maximum tool executions across all loop iterations |
| `AGENT_MAX_REPLANS` | `2` | Maximum follow-up plans per agent turn |
| `AGENT_LOOP_STALL_LIMIT` | `2` | Stop after this many iterations with no successful tool result |
| `AGENT_LOOP_TIME_BUDGET_MS` | `0` | Wall-clock budget for the execution loop (`0` = unlimited) |
| `AGENT_LOOP_REPLAN_ON_FAILURE` | `true` | Allow replanning after failed/aborted iterations |
| `AGENT_AUTO_RETRY_TRANSIENT` | `true` | Retry a transient tool failure once (timeouts, 429/503, connection errors) |
| `AGENT_TOOL_RETRY_BACKOFF_MS` | `250` | Base delay between tool retry attempts |
| `AGENT_TOOL_RETRY_BACKOFF_MAX_MS` | `2000` | Maximum backoff delay between tool retry attempts |
| `AGENT_OBSERVATION_MAX_FACTS` | `5` | Maximum extracted facts per observation |
| `AGENT_OBSERVATION_SUMMARY_CHARS` | `500` | Maximum summary length for an observation |
| `AGENT_REFLECTION_RETRY_TRANSIENT` | `false` | Return `continue` for transient failures instead of `abort` |
| `AGENT_REFLECTION_PARTIAL_VERDICT` | `complete` | Verdict when required steps fail but partial results exist |
| `AGENT_REFLECTION_MAX_RECOMMENDATIONS` | `5` | Maximum reflection recommendations |
| `AGENT_REFLECTION_COUNT_SKIPPED` | `true` | Count skipped dependent steps as failures |
| `AGENT_MODEL_REFLECTION_ENABLED` | `false` | Let the model judge observations; the deterministic verdict is used if the model fails |
| `AGENT_HUMAN_APPROVAL_ENABLED` | `true` | Ask the user to approve confirmation-gated (write) tools |
| `AGENT_APPROVAL_TIMEOUT_SECONDS` | `120` | Pending approval lifetime; a timeout is a denial |
| `AGENT_MAX_SELECTED_TOOLS` | `4` | Maximum autonomous tool schemas exposed to the model per step |
| `AGENT_TOOL_SELECTION_FALLBACK` | `true` | Expose all autonomous tools when no keyword/pattern matches |
| `AGENT_TOOL_CHAINING_ENABLED` | `true` | Allow `{{step_id.path}}` output references in chained tool steps/calls |
| `AGENT_TASK_PERSISTENCE_ENABLED` | `true` | Persist agent tasks and execution-loop checkpoints |
| `AGENT_CHECKPOINT_RECOVERY_ENABLED` | `true` | Allow listing/resuming tasks from checkpoints |
| `AGENT_TASK_MAX_CHECKPOINTS` | `100` | Maximum checkpoints retained per task |
| `AGENT_TASK_STALE_SECONDS` | `300` | Age after which an unfinished running task is marked interrupted |

### Frontend (`frontend/.env`)

| Variable | Default | Description |
|----------|---------|-------------|
| `VITE_API_URL` | `http://127.0.0.1:5000` | Backend API base URL |

## 🔌 Key API Endpoints

All backend routes are prefixed with `/api`.

| Endpoint | Method | Description |
|----------|--------|-------------|
| `/api/health` | GET | Health check |
| `/api/auth/register` | POST | User registration |
| `/api/auth/login` | POST | User login (JWT) |
| `/api/auth/logout` | POST | Logout / revoke token |
| `/api/chat/...` | — | Unified chat (SSE streaming, messages, history) |
| `/api/agent/tasks` | GET | List persisted Agent Core tasks (owner-scoped) |
| `/api/agent/tasks/<task_id>` | GET/DELETE | Inspect or delete a persisted agent task |
| `/api/agent/tasks/<task_id>/checkpoints` | GET | List a task's checkpoint history |
| `/api/agent/tasks/<task_id>/resume` | POST | Resume an interrupted task from its latest checkpoint (JSON or SSE with `{"stream": true}`) |
| `/api/agent/tasks/<task_id>/cancel` | POST | Cancel a recoverable agent task |
| `/api/uploads` | POST | Upload a document |
| `/api/agent/tasks` | GET | List persisted Agent Core tasks (owner-scoped) |
| `/api/agent/tasks/<task_id>` | GET/DELETE | Inspect or delete a persisted agent task |
| `/api/agent/tasks/<task_id>/checkpoints` | GET | List a task's checkpoint history |
| `/api/agent/tasks/<task_id>/resume` | POST | Resume an interrupted task from its latest checkpoint (JSON or SSE with `{"stream": true}`) |
| `/api/agent/tasks/<task_id>/cancel` | POST | Cancel a recoverable agent task |

| `/api/documents` | GET | List user documents |
| `/api/document-intelligence/...` | — | Classify, summarize, compare, extract entities |
| `/api/knowledge-bases` | GET/POST | Manage RAG knowledge bases |
| `/api/knowledge-chat/...` | — | Chat over a knowledge base |
| `/api/knowledge-graph/...` | — | Entities, relationships, graph visualization |
| `/api/ai/research/...` | — | Deep research with citations |
| `/api/ai/hybrid/...` | — | Hybrid AI router endpoints |
| `/api/voice/...` | — | Speech-to-text |
| `/api/memory/...` | — | User memory and settings |

See the individual files under `backend/app/routes/` for full route details.

## 🧪 Scripts

### Backend
- `python run.py` — Start the Flask development server on port 5000
- `flask db upgrade` — Apply database migrations
- `python seed_models.py` — Seed default AI models into the database

### Frontend
- `npm run dev` — Start Vite dev server on port 5173
- `npm run build` — Build for production (`dist/`)
- `npm run preview` — Preview production build
- `npm run lint` — Run ESLint

## 🤖 AI Providers

### Ollama (local)
Install Ollama from https://ollama.com, then pull models:

```bash
ollama pull llama3.2
ollama pull gemma4:e4b
ollama pull llava:7b
ollama pull nomic-embed-text
```

Set `DEFAULT_AI_PROVIDER=ollama` in `backend/.env` to use local models only.

### Gemini (cloud)
Get an API key from https://aistudio.google.com/apikey, set `GEMINI_API_KEY` and `GEMINI_ENABLED=true` in `backend/.env`. The router will fall back across `GEMINI_FALLBACK_MODELS` when rate-limited.

## 🔒 Security Notes

- `.env` files containing secrets are gitignored — never commit them.
- Uploaded files and generated reports are stored in `private_uploads/` and `private_reports/`, outside the public web root.
- JWT access tokens expire after 1 hour by default; revoked tokens are tracked in a blocklist.
- The frontend dev server runs on `http://localhost:5173`; CORS is configured for that origin.

## 📋 Phase 17 Checkpoint

| Item | Status |
|------|--------|
| **Phase 16.11** | **Closed** |
| **Gate A — Planning Review** | **Complete** ✅ |
| **Gate B — Planning Acceptance** | **Approved** ✅ |
| **Gate C — Implementation Authorization** | **PENDING** ⏳ |
| Phase 16.11 Audits 1–3 | Complete |
| Regression baseline | 643 passed, 34 skipped, 0 failed |
| Documented limitations | 3 conditions carried forward (Gemini quota exhaustion, Excel ownership equivalence, partially verified scenarios) |
| Git restrictions | Active — no staging/commits/cleanup without explicit authorization |
| Production / test / config modifications | Not authorized |

**Next action:** Await the Gate C Implementation Authorization Proposal for review, including V-01, V-02, and V-03 validation scope.

**No implementation, staging, commits, or cleanup is authorized without explicit approval. The repository state remains preserved as previously reported.**

---

## 📄 License

This project is private/unlicensed unless otherwise specified.

## 🤝 Contributing

1. Fork the repository
2. Create a feature branch (`git checkout -b feature/your-feature`)
3. Commit your changes (`git commit -m "Add your feature"`)
4. Push to the branch (`git push origin feature/your-feature`)
5. Open a Pull Request
