"""
Document Status Repository
===========================
Handles all document_status table SQL operations for job tracking.
"""
import logging
from datetime import datetime, timedelta
from typing import Any

from supabase import create_client, Client

from src.core.config import get_settings

logger = logging.getLogger(__name__)


class DocumentStatusRepository:
    """Repository for document_status table operations."""
    
    def __init__(self):
        config = get_settings()
        self._client: Client = create_client(config.supabase_url, config.supabase_key)
        self._table = "document_status"
    
    def create_job(
        self,
        filename: str,
        s3_key: str = "",
        status: str = "processing",
        meta_data: dict | None = None
    ) -> dict[str, Any]:
        """
        Create a new job record.
        
        Args:
            filename: Original filename
            s3_key: S3 object key (can be empty initially)
            status: Job status (default: 'processing')
            meta_data: Additional metadata (e.g., size_bytes)
            
        Returns:
            The created job record with id
        """
        job_data = {
            "filename": filename,
            "s3_key": s3_key,
            "status": status,
            "meta_data": meta_data or {}
        }
        
        response = self._client.table(self._table).insert(job_data).execute()
        return response.data[0]
    
    def update_job(
        self,
        job_id: str,
        status: str | None = None,
        s3_key: str | None = None,
        error_message: str | None = None,
        error_type: str | None = None,
        completed_at: datetime | None = None
    ) -> None:
        """
        Update job status and related fields.
        
        Args:
            job_id: Job UUID
            status: New status ('processing', 'completed', 'failed', 'timeout')
            s3_key: S3 object key
            error_message: Error description (for failed jobs)
            error_type: 'user_error' or 'system_error'
            completed_at: Completion timestamp
        """
        updates = {}
        
        if status:
            updates["status"] = status
        
        if s3_key:
            updates["s3_key"] = s3_key
        
        if error_message:
            updates["error_message"] = error_message[:1000]  # Limit length
        
        if error_type:
            updates["error_type"] = error_type
        
        if completed_at:
            updates["completed_at"] = completed_at.isoformat()
        
        if updates:
            self._client.table(self._table).update(updates).eq("id", job_id).execute()
            logger.info("Updated job %s: %s", job_id, updates)
    
    def get_job(self, job_id: str) -> dict[str, Any] | None:
        """
        Get job by ID.
        
        Args:
            job_id: Job UUID
            
        Returns:
            Job record or None if not found
        """
        response = self._client.table(self._table).select("*").eq("id", job_id).execute()
        return response.data[0] if response.data else None
    
    def cleanup_stale_jobs(self, timeout_minutes: int = 15) -> int:
        """
        Mark stale 'processing' jobs as 'timeout'.
        
        Args:
            timeout_minutes: Jobs older than this are marked as timeout
            
        Returns:
            Count of jobs cleaned up
        """
        cutoff_time = (datetime.utcnow() - timedelta(minutes=timeout_minutes)).isoformat()
        
        result = self._client.table(self._table).update({
            "status": "timeout",
            "error_message": f"Processing exceeded {timeout_minutes} minute timeout",
            "error_type": "system_error"
        }).eq("status", "processing").lt("created_at", cutoff_time).execute()
        
        count = len(result.data) if result.data else 0
        logger.info("Cleaned up %d stale jobs", count)
        
        return count
