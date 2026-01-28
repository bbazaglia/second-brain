"""
Ingestion Service
=================
Business logic for ingesting content into the knowledge base.
Implements async job tracking with status updates.
"""
import logging
import json
from typing import BinaryIO, Any, TYPE_CHECKING

import boto3

if TYPE_CHECKING:
    from src.core.config import Settings
    from src.repositories.s3 import S3Repository
    from src.repositories.document_status import DocumentStatusRepository

logger = logging.getLogger(__name__)


class IngestionService:
    """Service for ingesting PDFs into the knowledge base with job tracking."""
    
    def __init__(
        self,
        config: "Settings",
        s3_repo: "S3Repository",
        doc_status_repo: "DocumentStatusRepository",
    ):
        self._config = config
        self._s3_repo = s3_repo
        self._doc_status_repo = doc_status_repo
    
    def ingest_pdf(self, file_obj: BinaryIO, filename: str, file_size: int) -> dict[str, Any]:
        """
        Ingest PDF via S3 + Lambda with status tracking.
        
        Atomicity strategy:
        1. Create DB record first (cheap, easy to rollback)
        2. Upload to S3 (if fails, mark job as failed)
        3. Trigger Lambda (if fails, mark job as failed)
        
        Args:
            file_obj: PDF file data
            filename: Original filename
            file_size: Size in bytes
            
        Returns:
            Dictionary with job_id, status, and metadata
        """
        s3_key = None
        job_id = None
        
        try:
            job_record = self._doc_status_repo.create_job(
                filename=filename,
                s3_key="",
                status="processing",
                meta_data={"size_bytes": file_size}
            )
            job_id = job_record['id']
            logger.info("Created job record: %s for file: %s", job_id, filename)
            
            s3_result = self._s3_repo.upload_file(file_obj, filename, folder="pdfs")
            s3_key = s3_result["key"]
            logger.info("Uploaded to S3: %s", s3_result['url'])
            
            self._doc_status_repo.update_job(job_id, s3_key=s3_key)
            
            lambda_client = boto3.client('lambda', region_name=self._config.aws_region)
            response = lambda_client.invoke(
                FunctionName=self._config.lambda_function_name,
                InvocationType='Event',  # Async - returns immediately
                Payload=json.dumps({
                    "job_id": job_id,  # Pass job ID for status updates
                    "bucket": self._s3_repo.bucket_name,
                    "key": s3_key,
                    "filename": filename
                })
            )
            logger.info("Lambda triggered for job %s: %d", job_id, response['StatusCode'])
            
            return {
                "status": "processing",
                "job_id": job_id,
                "message": "PDF uploaded and processing started",
                "s3_location": s3_result["url"],
                "filename": filename
            }
            
        except Exception as e:
            logger.error("Ingestion failed for %s: %s", filename, e)
            
            if job_id:
                try:
                    self._doc_status_repo.update_job(
                        job_id,
                        status="failed",
                        error_message=f"Ingestion failed: {str(e)}",
                        error_type="system_error"
                    )
                    logger.info("Marked job %s as failed", job_id)
                except Exception as update_err:
                    logger.error("Failed to update job status: %s", update_err)
                
                if s3_key:
                    try:
                        self._s3_repo.delete_file(s3_key)
                        logger.info("Cleaned up S3 file: %s", s3_key)
                    except Exception as cleanup_err:
                        logger.warning("Failed to cleanup S3: %s", cleanup_err)
            
            raise
