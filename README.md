# Second Brain - RAG-Powered Learning Assistant

An AI-powered active recall engine that uses **Retrieval-Augmented Generation (RAG)** and **Spaced Repetition (FSRS)** to help you learn and retain information.

## Architecture

```
┌─────────────────────────────────────────────────────────────────────────┐
│                              INGESTION                                  │
│  PDF → LlamaIndex → Embeddings (OpenAI) → Supabase (pgvector)           │
└─────────────────────────────────────────────────────────────────────────┘
                                    ↓
┌─────────────────────────────────────────────────────────────────────────┐
│                         RETRIEVAL (Hybrid RAG)                          │
│  User Query → Semantic + Keyword → RRF Fusion → GPT-4o → Quiz Question │
└─────────────────────────────────────────────────────────────────────────┘
                                    ↓
┌─────────────────────────────────────────────────────────────────────────┐
│                         SPACED REPETITION                               │
│  Quiz Question → User Rating → FSRS Algorithm → Scheduled Review        │
└─────────────────────────────────────────────────────────────────────────┘
```

> **Deep Dive:** See [architecture.md](architecture.md) for detailed technical documentation, component diagrams, and design decisions.

## Tech Stack

| Component                 | Technology                    |
|---------------------------|-------------------------------|
| **Frontend**              | Streamlit                     |
| **API Framework**         | FastAPI                       |
| **LLM Orchestration**     | LlamaIndex                    |
| **Vector Database**       | Supabase (pgvector)           |
| **LLM Provider**          | OpenAI GPT-4o                 |
| **Embeddings**            | OpenAI text-embedding-3-small |
| **Spaced Repetition**     | FSRS Algorithm                |
| **Serverless Processing** | AWS Lambda                    |
| **Storage**               | AWS S3                        |
| **Containerization**      | Docker                        |
| **IaC**                   | AWS SAM                       |

## Features

- **PDF Ingestion**: Upload PDFs to build your knowledge base
- **Hybrid Search**: Combines semantic (vector) + keyword (full-text) search for robust retrieval
- **RAG Pipeline**: Retrieval-augmented generation over your knowledge base
- **Adaptive Quiz Generation**: AI creates questions connecting new and existing knowledge
- **Spaced Repetition**: FSRS algorithm schedules optimal review times
- **Streamlit UI**: Simple, intuitive interface for studying
- **Serverless PDF Processing**: AWS Lambda for zero-RAM PDF handling

---

## Quick Start

### Prerequisites

- [Docker](https://www.docker.com/get-started) and Docker Compose
- [Supabase](https://supabase.com/) account (free tier works)
- [OpenAI](https://platform.openai.com/) API key
- [AWS Account](https://aws.amazon.com/) (required for S3 storage + Lambda processing)

### 1. Clone Repository

```bash
git clone <repo-url>
cd secondBrain
```

### 2. Set Up Supabase Database

1. Create a new project at [supabase.com](https://supabase.com/)
2. Go to **SQL Editor** and run the contents of `schema.sql`
3. Go to **Project Settings** → **Database** → Copy the **Connection string (URI)**
   - Use the **Pooler connection** (port 6543) for free tier

### 3. Configure Environment

Create a `.env` file in the project root:

```env
# OpenAI
OPENAI_API_KEY=sk-your-key-here

# Supabase
SUPABASE_URL=https://your-project.supabase.co
SUPABASE_KEY=your-anon-key
DB_CONNECTION_STRING=postgresql://postgres.xxx:password@aws-0-region.pooler.supabase.com:6543/postgres

# AWS (required - S3 for storage, Lambda for async PDF processing)
AWS_ACCESS_KEY_ID=your-access-key
AWS_SECRET_ACCESS_KEY=your-secret-key
AWS_REGION=us-east-1
S3_BUCKET_NAME=your-bucket-name
LAMBDA_FUNCTION_NAME=second-brain-pdf-processor-dev

# Hybrid Search Settings
SIMILARITY_CUTOFF=0.50  # Minimum RRF score threshold for hybrid search (0-1)
                        # 0.40 = Looser matching (more results)
                        # 0.50 = Balanced (recommended)
                        # 0.60 = Stricter (fewer false positives)
```

### 4. Run with Docker

```bash
docker-compose up --build
```

This starts both the FastAPI backend and Streamlit frontend.

**Access the application:**
- **Streamlit UI**: http://localhost:8501
- **API**: http://localhost:8000 (redirects to Streamlit)

### 5. Local Development (Optional)

If you prefer running without Docker:

```bash
# Terminal 1: Start API
uvicorn src.api.app:app --reload

# Terminal 2: Start Streamlit
streamlit run streamlit_app.py
```

---

## API Endpoints

### Ingestion Routes

| Endpoint | Method | Description |
|----------|--------|-------------|
| `/ingest/pdf` | POST | Upload PDF for async processing (returns job_id) |
| `/ingest/documents` | GET | List all indexed documents with download URLs |
| `/ingest/documents/{filename}` | DELETE | Delete document from vector store and S3 |
| `/ingest/status/{job_id}` | GET | Check status of async ingestion job |
| `/ingest/cleanup-stale-jobs` | POST | Mark stale jobs as timeout (for maintenance) |

### Quiz & Review Routes

| Endpoint | Method | Description |
|----------|--------|-------------|
| `/quiz` | POST | Generate quiz question using RAG (saves flashcard) |
| `/review` | POST | Submit review rating (1-4), reschedule via FSRS |
| `/cards` | GET | Get flashcards due for review (limit=10 default) |

### System Routes

| Endpoint | Method | Description |
|----------|--------|-------------|
| `/health` | GET | Health check with connection status |
| `/` | GET | Redirects to Streamlit UI |

> **Note:** All API endpoints are accessible through the Streamlit UI at http://localhost:8501. Direct API access is at http://localhost:8000.

---

## Docker Services

When running `docker-compose up`, the following services are started:

| Service   | Port | Description                    |
|-----------|------|--------------------------------|
| api       | 8000 | FastAPI backend                |
| streamlit | 8501 | Streamlit frontend (main UI)   |

---

## Lambda Deployment

Required for PDF processing. Lambda handles async PDF parsing with zero RAM usage on your API server.

### Prerequisites

- [AWS CLI](https://aws.amazon.com/cli/)
- [AWS SAM CLI](https://docs.aws.amazon.com/serverless-application-model/latest/developerguide/install-sam-cli.html)
- Docker (for building)

### Deploy

```bash
cd lambda_function

# Build
sam build --use-container

# Deploy (first time)
sam deploy --guided

# Deploy (subsequent)
sam deploy
```

### Test Lambda

```bash
# Upload test file to S3
aws s3 cp test.pdf s3://your-bucket/pdfs/test.pdf

# Invoke Lambda (requires job_id for status tracking)
aws lambda invoke \
  --function-name second-brain-pdf-processor-dev \
  --payload '{"job_id":"test-job-123","bucket":"your-bucket","key":"pdfs/test.pdf","filename":"test.pdf"}' \
  --cli-binary-format raw-in-base64-out \
  response.json

cat response.json
```

> **Note:** In production, the API automatically generates the `job_id` and tracks status in the `document_status` table.

---

## How It Works

### 1. PDF Ingestion Pipeline
1. Upload PDF via Streamlit UI
2. API creates job record in `document_status` table (status: `processing`)
3. PDF is streamed to S3 via `boto3.upload_fileobj()`
4. API returns immediately with `job_id` for tracking
5. AWS Lambda is triggered asynchronously
6. Lambda downloads from S3, extracts text, chunks, and embeds
7. Lambda updates job status to `completed` or `failed`
8. Embeddings are stored in Supabase pgvector

**⏰ Important:** Processing is asynchronous and takes **30-60 seconds**. 

**Job Status Tracking:**
- Poll `/ingest/status/{job_id}` to check progress
- Status types: `processing`, `completed`, `failed`, `timeout`
- Error types: `user_error` (bad PDF) vs `system_error` (Lambda/S3 issue)
- Streamlit UI automatically polls and shows live status updates

### 2. RAG Retrieval (Hybrid Search)
When you search for a topic, the system uses **hybrid search** combining two methods:

1. **Semantic Search**: Converts query to embedding, finds similar vectors in pgvector
2. **Keyword Search**: PostgreSQL full-text search for exact term matches
3. **RRF Fusion**: Merges results using Reciprocal Rank Fusion algorithm

This solves common retrieval problems:
- Acronyms like "FSRS" are found by keyword search
- Conceptual queries like "memory techniques" are found by semantic search
- Combined ranking ensures the best results surface

**Similarity Filtering:**
Results are filtered by semantic similarity threshold (default: 0.50):
- **0.40**: Looser matching (more results, some noise)
- **0.50**: Balanced (recommended)
- **0.60**: Stricter (fewer false positives)

Configure via `SIMILARITY_CUTOFF` in `.env`. Check Docker logs to see actual scores and tune accordingly.

### 3. Adaptive Quiz Generation
The AI analyzes relationships between your search query and retrieved context, generating scenario-based questions that strengthen connections.

### 4. Spaced Repetition (FSRS)
After reviewing a card, your rating (1-4) feeds the FSRS algorithm:
- **1 (Again)**: Reset to 1 day, decrease ease
- **2 (Hard)**: Small interval increase, decrease ease
- **3 (Good)**: Standard interval increase
- **4 (Easy)**: Large interval increase, increase ease

The algorithm calculates the optimal next review date based on your performance.

**How the Scheduler Works:**
The FSRS scheduler is **event-driven**, not a background task or cron job. Here's how it works:

1. **On Review**: When you review a card, the scheduler calculates the next review date and stores it in the database (`due_date` column)
2. **On Query**: When you call `/cards`, the system queries the database for cards where `due_date <= now()`
3. **Persistence**: All scheduling state is stored in Supabase, so it persists even when Docker is stopped
4. **Recovery**: If Docker is down for days, when it comes back up, all overdue cards will be found by the database query - no background process needed.

The "scheduling" is just storing a future timestamp in the database. The database persists the state, so the app doesn't need to run continuously.

---

## License

MIT
