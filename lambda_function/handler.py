"""
AWS Lambda Handler for PDF Processing
======================================
Full LlamaIndex version with job status tracking.
Implements idempotency and proper error handling.
"""
import os
import json
from datetime import datetime
from io import BytesIO

import boto3

from pypdf import PdfReader

# LlamaIndex for proper chunking and vector storage
from llama_index.core import Document, VectorStoreIndex, StorageContext, Settings
from llama_index.vector_stores.supabase import SupabaseVectorStore
from llama_index.embeddings.openai import OpenAIEmbedding

# Supabase for job status tracking
from supabase import create_client

s3 = boto3.client('s3')

Settings.embed_model = OpenAIEmbedding(
    model="text-embedding-3-small",
    api_key=os.environ.get('OPENAI_API_KEY')
)

# Initialize Supabase client (reuse across warm starts)
try:
    supabase = create_client(
        os.environ.get('SUPABASE_URL'),
        os.environ.get('SUPABASE_KEY')
    )
    print("✓ Supabase client initialized")
except Exception as e:
    print(f"✗ Failed to initialize Supabase client: {e}")
    supabase = None


def update_status(job_id, status, error=None, error_type=None):
    """
    Helper to update job status in Supabase.
    Swallows exceptions to prevent status update failures from breaking the Lambda.
    
    Args:
        job_id: UUID of the job
        status: New status ('processing', 'completed', 'failed', 'timeout')
        error: Optional error message
        error_type: Optional error type ('user_error' or 'system_error')
    """
    if not job_id or not supabase:
        return
    
    data = {"status": status}
    
    if status == "completed":
        data["completed_at"] = datetime.now().isoformat()
    
    if error:
        data["error_message"] = str(error)[:1000]  # Limit error message length
        data["error_type"] = error_type or "system_error"
    
    try:
        supabase.table("document_status").update(data).eq("id", job_id).execute()
        print(f"✓ Updated job {job_id} to {status}")
    except Exception as e:
        # Log but don't raise - status update failures shouldn't kill the Lambda
        print(f"✗ Failed to update status for job {job_id}: {e}")


def check_idempotency(job_id):
    """
    Check if this job has already been processed (idempotency guard).
    Prevents duplicate processing if Lambda is invoked multiple times.
    
    Args:
        job_id: UUID of the job
        
    Returns:
        True if job is already completed/failed, False otherwise
    """
    if not job_id or not supabase:
        return False
    
    try:
        result = supabase.table("document_status").select("status").eq("id", job_id).execute()
        if result.data and result.data[0]['status'] in ('completed', 'failed'):
            print(f"✓ Job {job_id} already processed (status: {result.data[0]['status']})")
            return True
    except Exception as e:
        print(f"✗ Idempotency check failed: {e}")
    
    return False


def clean_connection_string(conn_str: str) -> str:
    """Remove query params from connection string."""
    if '?' in conn_str:
        conn_str = conn_str.split('?')[0]
    return conn_str


def get_vector_store():
    """Connect to Supabase vector store."""
    conn_str = clean_connection_string(os.environ.get('DB_CONNECTION_STRING', ''))
    
    return SupabaseVectorStore(
        postgres_connection_string=conn_str,
        collection_name="second_brain"
    )


def save_to_brain(documents):
    """
    Save documents using LlamaIndex.
    This handles chunking, embedding, and storage automatically.
    """
    vector_store = get_vector_store()
    storage_context = StorageContext.from_defaults(vector_store=vector_store)
    
    # chunk → embed → store
    VectorStoreIndex.from_documents(documents, storage_context=storage_context)


def lambda_handler(event, context):
    """
    Main Lambda entry point with job status tracking.
    
    Expected event:
    {
        "job_id": "uuid",
        "bucket": "second-brain-uploads",
        "key": "pdfs/abc123_document.pdf",
        "filename": "document.pdf"
    }
    """
    print(f"Event: {json.dumps(event)}")
    
    job_id = event.get('job_id')
    
    # Idempotency check - prevent duplicate processing
    if check_idempotency(job_id):
        return {
            'statusCode': 200,
            'body': json.dumps({'status': 'already_processed'})
        }
    
    # Mark as started
    update_status(job_id, "processing")
    
    try:
        # --- EXTRACT EVENT DATA ---
        bucket = event.get('bucket')
        s3_key = event.get('key')
        original_filename = event.get('filename', s3_key.split('/')[-1] if s3_key else 'unknown.pdf')
        
        if not bucket or not s3_key:
            raise ValueError("Missing bucket or key")
        
        print(f"Processing: s3://{bucket}/{s3_key}")
        
        # --- DOWNLOAD FROM S3 ---
        response = s3.get_object(Bucket=bucket, Key=s3_key)
        pdf_bytes = response['Body'].read()
        file_size = len(pdf_bytes)
        
        print(f"Downloaded {file_size} bytes")
        
        # --- PARSE PDF (USER ERROR if this fails) ---
        try:
            reader = PdfReader(BytesIO(pdf_bytes))
        except Exception as e:
            error_msg = f"Invalid PDF: {str(e)}"
            print(f"✗ {error_msg}")
            update_status(job_id, "failed", error=error_msg, error_type="user_error")
            return {
                'statusCode': 400,
                'body': json.dumps({'error': error_msg})
            }
        
        # --- EXTRACT TEXT ---
        text_parts = []
        for page in reader.pages:
            if page_text := page.extract_text():
                text_parts.append(page_text)
        
        text_content = "\n".join(text_parts)
        page_count = len(reader.pages)
        
        print(f"Extracted {len(text_content)} chars from {page_count} pages")
        
        if not text_content.strip():
            error_msg = "No extractable text in PDF"
            print(f"✗ {error_msg}")
            update_status(job_id, "failed", error=error_msg, error_type="user_error")
            return {
                'statusCode': 400,
                'body': json.dumps({'error': error_msg})
            }
        
        # --- CREATE LLAMAINDEX DOCUMENT ---
        documents = [Document(
            text=text_content,
            metadata={
                "filename": original_filename,
                "type": "pdf",
                "size_bytes": file_size,
                "page_count": page_count,
                "s3_bucket": bucket,
                "s3_key": s3_key,
                "source": "lambda",
                "job_id": job_id
            }
        )]
        
        # --- SAVE WITH CHUNKING ---
        save_to_brain(documents)
        
        print(f"✓ Saved to vector DB with chunking")
        
        # Mark as completed
        update_status(job_id, "completed")
        
        return {
            'statusCode': 200,
            'body': json.dumps({
                'status': 'success',
                'filename': original_filename,
                'pages': page_count,
                'characters': len(text_content),
                's3_location': f"s3://{bucket}/{s3_key}"
            })
        }
        
    except Exception as e:
        print(f"✗ Error: {e}")
        import traceback
        traceback.print_exc()
        
        # Mark as failed (SYSTEM ERROR)
        update_status(job_id, "failed", error=str(e), error_type="system_error")
        
        return {
            'statusCode': 500,
            'body': json.dumps({'error': str(e)})
        }
