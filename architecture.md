## System Overview

```
┌─────────────────────────────────────────────────────────────────────────────┐
│                            PRESENTATION LAYER                               │
│  ┌────────────────────────────┐  ┌────────────────────────────────┐         │
│  │      Streamlit UI          │  │         FastAPI                │         │
│  │  - PDF Upload              │  │  - REST endpoints              │         │
│  │  - Quiz Interface          │◄─┤  - Input validation            │         │
│  │  - Review Cards            │  │  - CORS, error handling        │         │
│  └────────────────────────────┘  └────────────────────────────────┘         │
└──────────────────────────────────────────┬──────────────────────────────────┘
                                           │
┌──────────────────────────────────────────▼──────────────────────────────────┐
│                            BUSINESS LOGIC LAYER                             │
│  ┌─────────────────┐  ┌─────────────────┐  ┌─────────────────┐              │
│  │   Ingestion     │  │      RAG        │  │  Spaced Rep     │              │
│  │   Pipeline      │  │    Pipeline     │  │   (FSRS)        │              │
│  │                 │  │                 │  │                 │              │
│  │ PDF → Chunk     │  │ Query→Retrieve  │  │ Rating→Schedule │              │
│  │ → Embed         │  │ →Augment→Gen    │  │ →Update DB      │              │
│  │ → Store         │  │                 │  │                 │              │
│  └────────┬────────┘  └────────┬────────┘  └────────┬────────┘              │
└───────────┼────────────────────┼────────────────────┼───────────────────────┘
            │                    │                    │
┌───────────▼────────────────────▼────────────────────▼────────────────────────┐
│                              DATA LAYER                                      │
│  ┌──────────────────┐  ┌──────────────────┐  ┌──────────────────┐            │
│  │ Supabase         │  │  Supabase SQL    │  │    AWS S3        │            │
│  │ pgvector         │  │  - flashcards    │  │  (PDF Archive)   │            │
│  │ (Vector Store)   │  │  - document_     │  │                  │            │
│  │                  │  │    status        │  │                  │            │
│  └──────────────────┘  └──────────────────┘  └──────────────────┘            │
└──────────────────────────────────────────────────────────────────────────────┘
            │
┌───────────▼──────────────────────────────────────────────────────────────────┐
│                           EXTERNAL SERVICES                                  │
│  ┌─────────────────────┐  ┌─────────────────────┐                            │
│  │   OpenAI API        │  │   AWS Lambda        │                            │
│  │ - Embeddings        │  │ - Async PDF         │                            │
│  │ - GPT-4o (LLM)      │  │   processing        │                            │
│  └─────────────────────┘  └─────────────────────┘                            │
└──────────────────────────────────────────────────────────────────────────────┘
```

---

## RAG Pipeline

### Indexing Phase (During Ingestion)

```
Document ─────► Chunking ─────► Embedding ─────► Vector Store
    │              │               │                  │
    │              │               │                  └── Supabase pgvector
    │              │               └── OpenAI text-embedding-3-small
    │              └── LlamaIndex (~512 token chunks)
    └── PDF text
```

**Code Flow:**
1. `routes/ingestion.py` receives document via `/ingest/pdf` endpoint
2. Streams file to S3, triggers Lambda with job tracking
3. Lambda creates `Document` object with text and metadata
4. Lambda calls LlamaIndex which chunks, embeds, and stores automatically

### Query Phase (During /quiz)

```
User Query
    │
    ▼
Embed Query ──── "AI Agents" → [0.23, 0.87, ...] (1536-dim vector)
    │
    ▼
Similarity Search ──── Cosine distance in pgvector
    │
    ▼
Retrieve Context ──── Top-K most relevant chunks
    │
    ▼
Augment Prompt ──── Query + Context + Custom Template (services/quiz.py)
    │
    ▼
Generate Response ──── GPT-4o produces grounded answer
    │
    ▼
Return to User
```

**Code Flow:**
1. `routes/quiz.py:/quiz` receives topic
2. `services/quiz.py` calls `vector_repo.query()` with QUIZ_PROMPT template
3. `VectorStoreIndex.from_vector_store()` loads index
4. `query_engine.query()` executes full RAG pipeline with similarity filtering

---

## Hybrid Search

Hybrid search combines two complementary retrieval methods for better results:

### Why Hybrid Search?

| Method | Strengths | Weaknesses |
|--------|-----------|------------|
| **Semantic (Vector)** | Understands meaning, synonyms, context | Poor with acronyms, exact terms |
| **Keyword (Full-text)** | Exact matches, technical terms, acronyms | No understanding of meaning |

**Example:** Query "FSRS algorithm"
- Semantic alone: May miss exact "FSRS" acronym matches
- Keyword alone: Finds "FSRS" but misses "spaced repetition" context
- Hybrid: Finds both, ranks by combined relevance

### How It Works

```
User Query: "reinforcement learning"
       │
       ├──► Semantic Search (pgvector)
       │    └── Top 10 by cosine similarity
       │
       ├──► Keyword Search (PostgreSQL FTS)
       │    └── Top 10 by ts_rank
       │
       └──► RRF Fusion
            └── Score = 1/(k + semantic_rank) + 1/(k + keyword_rank)
            └── k = 60 (standard constant)
                 │
                 ▼
            Merged & Ranked Results
                 │
                 ▼
            Filter by Similarity Threshold
                 │
                 ▼
            Return Top-K
```

### Configuration

```bash
# .env settings
SIMILARITY_CUTOFF=0.50      # Semantic similarity threshold (0-1)
USE_HYBRID_SEARCH=true      # Enable/disable hybrid search
SEMANTIC_WEIGHT=1.0         # Weight for vector search in RRF
FULLTEXT_WEIGHT=1.0         # Weight for keyword search in RRF
```

### Database Setup

The `schema.sql` file includes:
1. `content_tsvector` column on `vecs.second_brain` for pre-computed search vectors
2. Auto-update trigger to populate tsvector on insert
3. `hybrid_search()` PostgreSQL function for RRF-based retrieval

### Debugging

Check logs for hybrid search details:
```
INFO - Hybrid querying 'learning' with top_k=1, similarity_cutoff=0.50
INFO - Keyword search found 5 results for 'learning'
INFO - RRF merged 3 semantic + 5 keyword = 7 unique results
```

---

## Component Integration

```
┌──────────────────────────────────────────────────────────────────────────────┐
│                          INTEGRATION POINTS                                  │
│                                                                              │
│  1. API ←→ LlamaIndex                                                        │
│     └── VectorStoreIndex, Document, StorageContext classes                   │
│     └── Query engines configured with custom prompts                         │
│                                                                              │
│  2. LlamaIndex ←→ Supabase                                                   │
│     └── SupabaseVectorStore adapter                                          │
│     └── Connection string cleaned for pgbouncer compatibility                │
│                                                                              │
│  3. LlamaIndex ←→ OpenAI                                                     │
│     └── Embeddings: text-embedding-3-small (automatic)                       │
│     └── LLM: GPT-4o configured in Settings.llm                               │
│                                                                              │
│  4. API ←→ Supabase (Direct)                                                 │
│     └── supabase-py client for flashcards and document_status tables         │
│     └── CRUD operations for spaced repetition and job tracking               │
│                                                                              │
│  5. API ←→ AWS (S3 + Lambda)                                                 │
│     └── boto3 for S3 uploads and Lambda invocation                           │
│     └── Async processing decouples upload from parsing                       │
└──────────────────────────────────────────────────────────────────────────────┘
```

---

## API Endpoints

### Ingestion Routes (`/ingest/*`)

| Endpoint | Method | Description |
|----------|--------|-------------|
| `/ingest/pdf` | POST | Upload PDF for async processing via S3 + Lambda |
| `/ingest/documents` | GET | List all indexed documents with download URLs |
| `/ingest/documents/{filename}` | DELETE | Delete document from vector store and S3 |
| `/ingest/status/{job_id}` | GET | Check status of async ingestion job |
| `/ingest/cleanup-stale-jobs` | POST | Mark timeout jobs (stuck in 'processing' > 15min) |

### Quiz Routes

| Endpoint | Method | Description |
|----------|--------|-------------|
| `/quiz` | POST | Generate quiz question using RAG (saves to flashcards) |
| `/review` | POST | Submit review rating (1-4) and reschedule card |
| `/cards` | GET | Get flashcards due for review (limit=10 default) |

### System Routes

| Endpoint | Method | Description |
|----------|--------|-------------|
| `/health` | GET | Health check with connection status to all services |
| `/` | GET | Redirect to `/health` |

---

## PDF Processing Paths

### Asynchronous (`/ingest/pdf`)

```
Client ──► FastAPI (10MB limit) ──► boto3.upload_fileobj() ──► S3
                                                      │                    │
                                              (streams chunks)             │
                                                      │                    │
                                                Return 202                 │
                                                 job_id                    │
                                                                           │
                                                                           ▼
                                                                    Lambda Trigger
                                                                           │
                                                                           ▼
                                                                    Lambda Function
                                                                           │
                                                               ┌───────────┴───────────┐
                                                               │  Download from S3     │
                                                               │  pypdf.PdfReader      │
                                                               │  LlamaIndex           │
                                                               │  Supabase pgvector    │
                                                               └───────────────────────┘
```

**Memory:** Minimal on API server - file streams directly to S3 in chunks via `boto3.upload_fileobj()`. Lambda uses its own allocation for processing.

---

## Spaced Repetition (FSRS)

### Algorithm Flow

```
User Rating (1-4)
       │
       ▼
┌──────────────────────────────────────────────────────────┐
│  FSRS Algorithm (scheduler.py)                           │
│                                                          │
│  Inputs:                                                 │
│  - current_state: {interval, ease, repetitions}          │
│  - rating: 1=Again, 2=Hard, 3=Good, 4=Easy               │
│                                                          │
│  Rating Logic:                                           │
│  - 1 (Again): interval=1, ease-=0.2, reps=0              │
│  - 2 (Hard):  interval*=1.2, ease-=0.15, reps+=1         │
│  - 3 (Good):  interval*=2.5, reps+=1                     │
│  - 4 (Easy):  interval*=1.3*ease, ease+=0.15, reps+=1    │
│                                                          │
│  Output:                                                 │
│  - new_state: Updated {interval, ease, repetitions}      │
│  - next_due_date: datetime.now() + interval days         │
└──────────────────────────────────────────────────────────┘
       │
       ▼
Supabase: UPDATE flashcards SET state=..., due_date=...
```

### State Storage (JSONB)

```json
{
  "interval": 5.5,
  "ease": 2.65,
  "repetitions": 3
}
```

---

## Async Job Tracking

### Document Status Flow

```
1. API creates job record (status: 'processing')
      │
      ▼
2. Upload to S3 and update job with s3_key
      │
      ▼
3. Trigger Lambda asynchronously
      │
      ▼
4. Lambda checks idempotency (prevents duplicate processing)
      │
      ▼
5. Lambda processes PDF
      │
      ├─► Success: Update status to 'completed'
      │
      └─► Failure: Update status to 'failed' + error_message + error_type
```

### Status Types

| Status | Meaning |
|--------|---------|
| `processing` | Job created, waiting for or being processed by Lambda |
| `completed` | Successfully processed and indexed |
| `failed` | Processing failed (see error_message and error_type) |
| `timeout` | Job stuck in 'processing' > 15 minutes (marked by cleanup endpoint) |

### Error Types

| Type | Description |
|------|-------------|
| `user_error` | Invalid PDF, corrupted file, no extractable text |
| `system_error` | Lambda timeout, S3 failure, database connection error |

### Job Status Schema (document_status table)

```json
{
  "id": "uuid",
  "filename": "document.pdf",
  "s3_key": "pdfs/abc123_document.pdf",
  "status": "completed",
  "error_message": null,
  "error_type": null,
  "meta_data": {"size_bytes": 1048576},
  "retry_count": 0,
  "created_at": "2026-01-28T10:00:00Z",
  "completed_at": "2026-01-28T10:00:45Z",
  "updated_at": "2026-01-28T10:00:45Z"
}
```

---

## Security Model

### Input Validation

| Layer | Protection |
|-------|------------|
| Pydantic | Field length limits, type validation |
| File | Extension validation, PDF format check |
| FastAPI | Request body size limits via python-multipart |

---

## Technical Decisions

| Decision | Reasoning | Alternative |
|----------|-----------|-------------|
| **LlamaIndex** | Purpose-built for RAG, handles chunking/embedding | LangChain (more general) |
| **Supabase pgvector** | Single DB for vectors + SQL | Pinecone (separate service) |
| **OpenAI Embeddings** | High quality, easy integration | Local models (slower, complex) |
| **Lambda for PDFs** | Zero RAM on API, scales independently | Celery (more infrastructure) |
| **FSRS Algorithm** | Research-backed, adaptive | SM-2 (simpler, less effective) |
| **boto3.upload_fileobj()** | Streams uploads directly to S3 in chunks | Loading entire file in RAM (OOM risk) |
| **SAM for IaC** | Version-controlled Lambda deployment | Console (manual, error-prone) |

---

## File Structure

```
secondBrain/
├── src/
│   ├── api/                    # Presentation Layer
│   │   ├── __init__.py
│   │   ├── app.py              # FastAPI setup, middleware, error handlers
│   │   ├── models.py           # Pydantic request/response models
│   │   ├── validators.py       # Input validation helpers
│   │   ├── exceptions.py       # Custom exception classes
│   │   └── routes/
│   │       ├── __init__.py
│   │       ├── ingestion.py    # /ingest/* endpoints
│   │       └── quiz.py         # /quiz, /review, /cards endpoints
│   ├── core/                   # Configuration & DI
│   │   ├── __init__.py
│   │   ├── config.py           # Settings from environment
│   │   └── dependencies.py     # FastAPI dependency injection
│   ├── services/               # Business Logic Layer
│   │   ├── __init__.py
│   │   ├── ingestion.py        # Content ingestion logic
│   │   ├── quiz.py             # Quiz generation + RAG
│   │   └── scheduler.py        # FSRS spaced repetition algorithm
│   └── repositories/           # Data Access Layer
│       ├── __init__.py
│       ├── flashcards.py       # Supabase SQL operations
│       ├── vector_store.py     # pgvector + hybrid search operations
│       ├── document_status.py  # Job tracking operations
│       └── s3.py               # AWS S3 operations
├── tests/                      # Unit tests (pytest)
│   ├── __init__.py
│   ├── test_scheduler.py       # FSRS algorithm tests
│   ├── test_quiz_service.py    # QuizService tests
│   ├── test_ingest.py          # IngestionService tests
│   └── test_query.py           # VectorStore query tests
├── scripts/                    # Debug/utility scripts
│   ├── debug_embeddings.py     # Check embeddings + DB connection
│   └── test_hybrid_search.py   # Compare vector vs hybrid search
├── lambda_function/
│   ├── handler.py              # Lambda entry point
│   ├── template.yaml           # SAM infrastructure definition
│   └── requirements.txt        # Lambda dependencies
├── docker-compose.yml          # Multi-container orchestration (API + Streamlit)
├── Dockerfile                  # API container definition
├── Dockerfile.streamlit        # Streamlit frontend container
├── streamlit_app.py            # Streamlit UI application
├── schema.sql                  # Database schema (tables + hybrid search setup)
├── requirements.txt            # Python dependencies
├── README.md                   # Quick start guide
└── architecture.md             # This file (detailed technical docs)
```

---

## Data Flow Summary

```
                    ┌─────────────────────────────────────┐
                    │       Streamlit UI (Port 8501)      │
                    │    - Upload PDFs                    │
                    │    - Generate Quizzes               │
                    │    - Review Cards                   │
                    └──────────────┬──────────────────────┘
                                   │ HTTP Requests
                                   ▼
                    ┌─────────────────────────────────────┐
                    │      FastAPI Backend (Port 8000)    │
                    └──────────────┬──────────────────────┘
                                   │
        ┌──────────────────────────┼──────────────────────────┐
        │                          │                          │
        ▼                          ▼                          ▼
   ┌─────────┐              ┌─────────┐               ┌─────────┐
   │ Ingest  │              │  Quiz   │               │ Review  │
   │ Content │              │ Request │               │  Card   │
   └────┬────┘              └────┬────┘               └────┬────┘
        │                        │                         │
        ▼                        ▼                         ▼
   ┌─────────┐              ┌─────────┐               ┌─────────┐
   │  S3 +   │              │   RAG   │               │  FSRS   │
   │ Lambda  │              │ Retrieve│               │ Schedule│
   └────┬────┘              └────┬────┘               └────┬────┘
        │                        │                         │
        ▼                        ▼                         ▼
   ┌────────────────────────────────────────────────────────────┐
   │                      Supabase                              │
   │  ┌──────────────┐  ┌──────────────┐  ┌──────────────┐      │
   │  │  pgvector    │  │  flashcards  │  │  document_   │      │
   │  │  (vectors)   │  │  (reviews)   │  │  status      │      │
   │  │              │  │              │  │  (jobs)      │      │
   │  └──────────────┘  └──────────────┘  └──────────────┘      │
   └────────────────────────────────────────────────────────────┘
```
