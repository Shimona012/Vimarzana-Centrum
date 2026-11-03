# Veritas Eprov v2.0

AI-powered credibility investigation platform.
Submit anything → get a full detective case file.

## Architecture

```
ANY INPUT
  → ingestion.py        (Layer 1 — extract text from anything)
  → case_generator.py   (Layer 2+4 — Groq AI builds full CaseFile JSON)
  → api.py              (FastAPI — POST /analyze)
  → index.html          (data-driven frontend — renders CaseFile JSON)
```

## File map

```
veritas-eprov/
├── app/
│   ├── __init__.py
│   ├── groq_client.py      Groq API wrapper (chat, chat_json)
│   ├── ingestion.py        Layer 1 — handles all input formats
│   ├── case_schema.py      CaseFile dataclass — single source of truth
│   ├── case_generator.py   Layer 2+4 — text → CaseFile JSON via Groq
│   └── api.py              FastAPI — /analyze and /analyze/file
├── frontend/
│   └── index.html          Fully data-driven UI (no hardcoded content)
├── tests/
│   └── test_schema.py
├── .env.example
├── requirements.txt
└── README.md
```

## Setup

```bash
# 1. Clone / unzip project
cd veritas-eprov

# 2. Virtual environment
python -m venv venv
source venv/bin/activate      # Windows: venv\Scripts\activate

# 3. Install dependencies
pip install -r requirements.txt

# 4. System dependencies (install separately)
#    Tesseract (image OCR):
#      Windows: https://github.com/UB-Mannheim/tesseract/wiki
#      Mac:     brew install tesseract
#      Linux:   sudo apt install tesseract-ocr
#
#    Poppler (scanned PDF):
#      Windows: https://github.com/oschwartz10612/poppler-windows
#      Mac:     brew install poppler
#      Linux:   sudo apt install poppler-utils
#
#    ffmpeg (video files):
#      Windows: winget install ffmpeg
#      Mac:     brew install ffmpeg
#      Linux:   sudo apt install ffmpeg

# 5. API keys
cp .env.example .env
# Edit .env — add GROQ_API_KEY at minimum

# 6. Run backend
uvicorn app.api:app --reload --port 8000

# 7. Open frontend
# Open frontend/index.html in your browser
# (or serve it: python -m http.server 3000 --directory frontend)
```

## API keys

| Key | Where | Free | Purpose |
|-----|-------|------|---------|
| GROQ_API_KEY | console.groq.com | Yes, no card | AI reasoning + audio + vision |
| TAVILY_API_KEY | app.tavily.com | Yes, 1000/mo | Web search (Layer 3, coming soon) |
| GOOGLE_CLOUD_VISION_KEY | console.cloud.google.com | Yes, 1000/mo | Better image OCR (optional) |

### Getting GROQ_API_KEY (takes 2 minutes)
1. Go to console.groq.com
2. Sign up with Google or email — no credit card
3. Left sidebar → API Keys → Create API Key
4. Copy key → paste in .env as GROQ_API_KEY=gsk_...

## Test it

```bash
# Health check
curl http://localhost:8000/health

# Analyse text
curl -X POST http://localhost:8000/analyze \
  -H "Content-Type: application/json" \
  -d '{"source": "A new study found eating ultra-processed foods increases mortality risk by 58%. The research followed 44,551 French adults over 7 years."}'

# Analyse URL
curl -X POST http://localhost:8000/analyze \
  -H "Content-Type: application/json" \
  -d '{"source": "https://www.bbc.com/news/science-environment-12345"}'

# Analyse file
curl -X POST http://localhost:8000/analyze/file \
  -F "file=@document.pdf"
```

## What comes next

- Layer 3: Tavily search integration — real web evidence per claim
- Layer 3b: Source quality scoring against known domain trust lists
- Pipeline orchestrator: parallel claim investigation
- Persistent case storage (SQLite)
- Case export to PDF
