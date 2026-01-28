"""
Ingestion Routes
================
Endpoints for ingesting content into the knowledge base.
Includes async job status tracking.
"""
import logging
from typing import Annotated
from datetime import datetime, timedelta

from fastapi import APIRouter, HTTPException, UploadFile, File, Depends, Request

from src.api.models import PdfIngestResponse
from src.api.validators import validate_pdf_upload, check_content_length
from src.core.dependencies import (
    get_ingestion_service,
    get_vector_store_repository,
    get_s3_repository,
    get_document_status_repository
)
from src.services.ingestion import IngestionService
from src.repositories.vector_store import VectorStoreRepository
from src.repositories.s3 import S3Repository
from src.repositories.document_status import DocumentStatusRepository

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/ingest", tags=["Ingestion"])

IngestionDep = Annotated[IngestionService, Depends(get_ingestion_service)]
VectorStoreDep = Annotated[VectorStoreRepository, Depends(get_vector_store_repository)]
S3Dep = Annotated[S3Repository, Depends(get_s3_repository)]
DocStatusDep = Annotated[DocumentStatusRepository, Depends(get_document_status_repository)]


@router.post("/pdf", response_model=PdfIngestResponse)
async def ingest_pdf(
    request: Request,
    service: IngestionDep,
    file: UploadFile = File(...),
) -> PdfIngestResponse:
    """Ingest PDF via S3 + Lambda. Size limit: 10MB."""
    try:
        check_content_length(request)
        
        file_size = await validate_pdf_upload(file)
        logger.info("PDF upload: %s (%d bytes)", file.filename, file_size)
        result = service.ingest_pdf(file.file, file.filename, file_size)
        return PdfIngestResponse(**result)
    except HTTPException:
        raise
    finally:
        await file.close()


@router.get("/documents")
async def list_documents(
    vector_store: VectorStoreDep,
    s3_repo: S3Dep
) -> dict:
    """Get list of all PDFs currently indexed in the knowledge base with download links."""
    try:
        documents = vector_store.list_documents()
        
        for doc in documents:
            if doc.get('s3_key'):
                try:
                    doc['download_url'] = s3_repo.get_presigned_url(
                        doc['s3_key'],
                        expires_in=3600
                    )
                except Exception as e:
                    logger.warning("Failed to generate URL for %s: %s", doc['filename'], e)
                    doc['download_url'] = None
            else:
                doc['download_url'] = None
        
        return {
            "count": len(documents),
            "documents": documents
        }
    except Exception as e:
        logger.error("Error listing documents: %s", e)
        raise HTTPException(status_code=500, detail=f"Failed to list documents: {str(e)}")


@router.delete("/documents/{filename}")
async def delete_document(
    filename: str,
    vector_store: VectorStoreDep,
    s3_repo: S3Dep,
    delete_from_s3: bool = True
) -> dict:
    """
    Delete a document from the knowledge base.
    
    Args:
        filename: The filename to delete
        delete_from_s3: Also delete from S3 (default: True)
    """
    try:
        documents = vector_store.list_documents()
        doc_to_delete = next((d for d in documents if d['filename'] == filename), None)
        
        if not doc_to_delete:
            raise HTTPException(status_code=404, detail=f"Document '{filename}' not found")
        
        deleted_chunks = vector_store.delete_document_by_filename(filename)
        
        s3_deleted = False
        if delete_from_s3 and doc_to_delete.get('s3_key'):
            try:
                s3_repo.delete_file(doc_to_delete['s3_key'])
                s3_deleted = True
                logger.info("Deleted from S3: %s", doc_to_delete['s3_key'])
            except Exception as e:
                logger.warning("Failed to delete from S3: %s", e)
        
        return {
            "status": "success",
            "filename": filename,
            "chunks_deleted": deleted_chunks,
            "s3_deleted": s3_deleted
        }
        
    except HTTPException:
        raise
    except Exception as e:
        logger.error("Error deleting document %s: %s", filename, e)
        raise HTTPException(status_code=500, detail=f"Failed to delete document: {str(e)}")


@router.get("/status/{job_id}")
async def get_ingestion_status(
    job_id: str,
    doc_status_repo: DocStatusDep
) -> dict:
    """
    Check the status of an ingestion job.
    
    Used by frontend to poll for job completion.
    
    Args:
        job_id: UUID of the ingestion job
        
    Returns:
        Job status object with duration_seconds
    """
    try:
        job = doc_status_repo.get_job(job_id)
        
        if not job:
            raise HTTPException(status_code=404, detail="Job not found")
        
        created_at = datetime.fromisoformat(job['created_at'].replace('Z', '+00:00'))
        updated_at = datetime.fromisoformat(job['updated_at'].replace('Z', '+00:00'))
        duration_seconds = (updated_at - created_at).total_seconds()
        
        return {
            **job,
            "duration_seconds": round(duration_seconds, 2)
        }
    except HTTPException:
        raise
    except Exception as e:
        logger.error("Error checking status for job %s: %s", job_id, e)
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/cleanup-stale-jobs")
async def cleanup_stale_jobs(
    doc_status_repo: DocStatusDep,
    timeout_minutes: int = 15
) -> dict:
    """
    Mark stale 'processing' jobs as 'timeout' if they've been running too long.
    
    Should be called periodically (e.g., via cron job or scheduled task).
    This prevents jobs from being stuck in 'processing' state forever if Lambda crashes.
    
    Args:
        timeout_minutes: Mark jobs as timeout if processing for longer than this (default: 15)
        
    Returns:
        Count of jobs cleaned up
    """
    try:
        count = doc_status_repo.cleanup_stale_jobs(timeout_minutes)
        
        return {
            "status": "success",
            "jobs_cleaned": count,
            "timeout_minutes": timeout_minutes
        }
    except Exception as e:
        logger.error("Error cleaning up stale jobs: %s", e)
        raise HTTPException(status_code=500, detail=str(e))
