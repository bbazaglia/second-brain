-- ==========================================
-- Supabase Database Schema for Second Brain
-- ==========================================
-- Run this SQL in your Supabase SQL Editor to create the required tables.
-- This file is idempotent - safe to run multiple times.
--
-- IMPORTANT: Run this AFTER ingesting at least one document, because the
-- vecs.second_brain table is created automatically by LlamaIndex/vecs library.

-- ==========================================
-- PART 1: Core Tables
-- ==========================================

-- ==========================================
-- Flashcards Table
-- ==========================================
-- Stores quiz questions and spaced repetition data
CREATE TABLE IF NOT EXISTS public.flashcards (
    id UUID DEFAULT gen_random_uuid() PRIMARY KEY,
    topic TEXT NOT NULL,
    question TEXT NOT NULL,
    answer TEXT NOT NULL DEFAULT 'Check context for answer',
    state JSONB,  -- Stores FSRS algorithm state (nullable, set after first review)
    due_date TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- Create indexes for efficient querying
CREATE INDEX IF NOT EXISTS idx_flashcards_due_date ON public.flashcards(due_date);
CREATE INDEX IF NOT EXISTS idx_flashcards_topic ON public.flashcards(topic);

-- Enable Row Level Security (RLS)
ALTER TABLE public.flashcards ENABLE ROW LEVEL SECURITY;

-- Allow all operations (adjust for production)
DROP POLICY IF EXISTS "Allow all operations on flashcards" ON public.flashcards;
CREATE POLICY "Allow all operations on flashcards" ON public.flashcards
    FOR ALL
    USING (true)
    WITH CHECK (true);

-- ==========================================
-- Document Status Table
-- ==========================================
-- Tracks async document ingestion jobs (S3 + Lambda pipeline)
CREATE TABLE IF NOT EXISTS public.document_status (
    id UUID DEFAULT gen_random_uuid() PRIMARY KEY,
    filename TEXT NOT NULL,
    s3_key TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'processing',
    -- Status: 'processing', 'completed', 'failed', 'timeout'
    error_message TEXT,
    error_type TEXT,  -- 'user_error' (bad PDF) vs 'system_error' (Lambda timeout)
    meta_data JSONB,
    retry_count INTEGER NOT NULL DEFAULT 0,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    started_processing_at TIMESTAMPTZ,
    completed_at TIMESTAMPTZ,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- Create indexes for faster lookups
CREATE INDEX IF NOT EXISTS idx_document_status_filename ON public.document_status(filename);
CREATE INDEX IF NOT EXISTS idx_document_status_status ON public.document_status(status);
CREATE INDEX IF NOT EXISTS idx_document_status_created_at ON public.document_status(created_at);

-- Enable Row Level Security (RLS)
ALTER TABLE public.document_status ENABLE ROW LEVEL SECURITY;

-- Allow all operations (adjust for production)
DROP POLICY IF EXISTS "Allow all operations on document_status" ON public.document_status;
CREATE POLICY "Allow all operations on document_status" ON public.document_status
    FOR ALL
    USING (true)
    WITH CHECK (true);

-- ==========================================
-- Shared Trigger Function
-- ==========================================
-- Automatically updates updated_at timestamp on row updates
CREATE OR REPLACE FUNCTION update_updated_at_column()
RETURNS TRIGGER AS $$
BEGIN
    NEW.updated_at = NOW();
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

-- Apply trigger to flashcards
DROP TRIGGER IF EXISTS update_flashcards_updated_at ON public.flashcards;
CREATE TRIGGER update_flashcards_updated_at
    BEFORE UPDATE ON public.flashcards
    FOR EACH ROW
    EXECUTE FUNCTION update_updated_at_column();

-- Apply trigger to document_status
DROP TRIGGER IF EXISTS update_document_status_updated_at ON public.document_status;
CREATE TRIGGER update_document_status_updated_at
    BEFORE UPDATE ON public.document_status
    FOR EACH ROW
    EXECUTE FUNCTION update_updated_at_column();

-- ==========================================
-- PART 2: Hybrid Search Setup
-- ==========================================
-- Combines pgvector similarity with PostgreSQL full-text search.
-- NOTE: The vecs.second_brain table must exist first (created by LlamaIndex).

-- Enable required extensions
CREATE EXTENSION IF NOT EXISTS "pg_trgm";

-- ==========================================
-- Full-Text Search Column & Index
-- ==========================================
-- Add tsvector column for pre-computed full-text search vectors
ALTER TABLE vecs.second_brain 
ADD COLUMN IF NOT EXISTS content_tsvector tsvector;

-- Create GIN index for fast full-text search
CREATE INDEX IF NOT EXISTS idx_second_brain_content_fts 
ON vecs.second_brain USING GIN (content_tsvector);

-- ==========================================
-- Populate Existing Rows
-- ==========================================
-- LlamaIndex stores _node_content as a JSON STRING containing a serialized node.
-- The actual text is in the 'text' field INSIDE that JSON.
UPDATE vecs.second_brain 
SET content_tsvector = to_tsvector(
    'english', 
    COALESCE(
        (metadata->>'_node_content')::jsonb->>'text',
        ''
    ) || ' ' || COALESCE(metadata->>'filename', '')
)
WHERE content_tsvector IS NULL;

-- ==========================================
-- Auto-Update Trigger for New Documents
-- ==========================================
-- Automatically populates tsvector when new rows are inserted
CREATE OR REPLACE FUNCTION update_content_tsvector()
RETURNS TRIGGER AS $$
BEGIN
    NEW.content_tsvector := to_tsvector(
        'english',
        COALESCE(
            (NEW.metadata->>'_node_content')::jsonb->>'text',
            ''
        ) || ' ' || COALESCE(NEW.metadata->>'filename', '')
    );
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS trig_update_content_tsvector ON vecs.second_brain;
CREATE TRIGGER trig_update_content_tsvector
BEFORE INSERT OR UPDATE ON vecs.second_brain
FOR EACH ROW
EXECUTE FUNCTION update_content_tsvector();

-- ==========================================
-- Hybrid Search Function
-- ==========================================
-- Combines vector similarity with full-text search using RRF (Reciprocal Rank Fusion)
CREATE OR REPLACE FUNCTION hybrid_search(
    query_embedding vector(1536),
    query_text text,
    match_count int DEFAULT 5,
    full_text_weight float DEFAULT 1.0,
    semantic_weight float DEFAULT 1.0,
    rrf_k int DEFAULT 60
)
RETURNS TABLE (
    id text,
    metadata jsonb,
    similarity float,
    text_rank float,
    combined_score float
)
LANGUAGE sql
AS $$
WITH semantic_search AS (
    -- Vector similarity search (cosine similarity)
    SELECT 
        s.id,
        s.metadata,
        1 - (s.vec <=> query_embedding) as similarity,
        ROW_NUMBER() OVER (ORDER BY s.vec <=> query_embedding) as rank_ix
    FROM vecs.second_brain s
    ORDER BY s.vec <=> query_embedding
    LIMIT match_count * 2
),
fulltext_search AS (
    -- Full-text search with ts_rank
    SELECT 
        s.id,
        s.metadata,
        ts_rank(s.content_tsvector, websearch_to_tsquery('english', query_text)) as text_rank,
        ROW_NUMBER() OVER (
            ORDER BY ts_rank(s.content_tsvector, websearch_to_tsquery('english', query_text)) DESC
        ) as rank_ix
    FROM vecs.second_brain s
    WHERE s.content_tsvector @@ websearch_to_tsquery('english', query_text)
    ORDER BY text_rank DESC
    LIMIT match_count * 2
)
SELECT
    COALESCE(ss.id, fs.id) as id,
    COALESCE(ss.metadata, fs.metadata) as metadata,
    COALESCE(ss.similarity, 0.0)::float as similarity,
    COALESCE(fs.text_rank, 0.0)::float as text_rank,
    (
        COALESCE(semantic_weight / (rrf_k + ss.rank_ix), 0.0) +
        COALESCE(full_text_weight / (rrf_k + fs.rank_ix), 0.0)
    )::float as combined_score
FROM semantic_search ss
FULL OUTER JOIN fulltext_search fs ON ss.id = fs.id
ORDER BY combined_score DESC
LIMIT match_count;
$$;

-- ==========================================
-- Notes
-- ==========================================
-- 1. Run PART 1 immediately after creating your Supabase project
-- 2. Run PART 2 after ingesting at least one document (vecs.second_brain must exist)
-- 3. The 'state' column stores FSRS algorithm state as JSONB
-- 4. RLS policies can be customized based on your authentication needs
-- 5. All statements use IF NOT EXISTS / OR REPLACE, so re-running is safe
-- 6. The hybrid_search() function is called by VectorStoreRepository.hybrid_query()
