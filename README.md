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
│   │   ├── agents/           # AI routing, chat orchestration, query classification
│   │   ├── models/           # SQLAlchemy models (users, conversations, documents, knowledge bases, graph, etc.)
│   │   ├── routes/           # REST API blueprints (auth, chat, documents, knowledge, research, voice, uploads, ...)
│   │   └── services/         # Business logic (chat, documents, embeddings, RAG, graph, research, weather, news, reports)
│   ├── migrations/           # Alembic database migrations
│   ├── private_uploads/      # User-uploaded files (outside web root, gitignored)
│   ├── private_reports/      # Generated PDF reports (gitignored)
│   ├── uploads/              # Local uploads (gitignored)
│   ├── venv/                 # Python virtual environment (gitignored)
│   ├── .env                  # Backend environment variables (gitignored)
│   ├── .env.example          # Example environment variables
│   ├── config.py             # Application configuration
│   ├── extensions.py
│   └── ...
├── frontend/                 # React + Vite frontend
│   ├── src/
│   │   ├── App.jsx
│   │   ├── main.jsx
│   │   ├── pages/
│   │   ├── components/
│   │   ├── hooks/
│   │   └── services/
│   ├── index.html
│   ├── package.json
│   ├── tailwind.config.js
│   └── vite.config.js
├── docs/                     # Documentation
│   └── ...
├── .gitignore              # Git ignore rules
└── README.md               # This file
```

## 🛠 Getting Started

### Prerequisites

- Python 3.11+
- Node.js 18+
- MySQL database
- Ollama (for local AI) or Google Gemini API key

### Backend Setup

```bash
cd backend
python -m venv venv
venv\Scripts\activate  # On Mac/Linux: source venv/bin/activate
pip install -r requirements.txt
cp .env.example .env  # Edit .env with your configuration
# Start the backend
python run.py  # or: flask run
```

### Frontend Setup

```bash
cd frontend
npm install
npm run dev  # Vite dev server at http://localhost:5173
```

### Environment Variables

See `.env.example` for all available configuration options, including:
- AI provider settings (Gemini, Ollama)
- Database connection strings
- Rate limits
- File upload settings
- And more...

## 📦 Available Scripts

### Backend
- `python run.py` - Start the Flask development server
- `flask run` - Alternative way to start Flask
- `python -m pytest` - Run tests

### Frontend
- `npm run dev` - Start Vite development server
- `npm run build` - Build for production
- `npm run lint` - Lint code

## 📄 License

This project is licensed under the MIT License.