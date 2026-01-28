"""
S3 Repository
=============
Handles all AWS S3 file storage operations.
"""
import logging
from typing import BinaryIO
from uuid import uuid4

import boto3
from botocore.exceptions import ClientError

from src.core.config import get_settings

logger = logging.getLogger(__name__)


class S3Repository:
    """Repository for S3 file operations."""
    
    def __init__(self):
        self._config = get_settings()
        self._client = None
    
    def _get_client(self):
        """Get or create S3 client."""
        if self._client is None:
            self._client = boto3.client(
                's3',
                aws_access_key_id=self._config.aws_access_key_id,
                aws_secret_access_key=self._config.aws_secret_access_key,
                region_name=self._config.aws_region
            )
        return self._client
    
    @property
    def bucket_name(self) -> str:
        """Get configured bucket name."""
        if not self._config.s3_bucket_name:
            raise ValueError("S3_BUCKET_NAME not configured")
        return self._config.s3_bucket_name
    
    def upload_file(
        self,
        file_obj: BinaryIO,
        filename: str,
        folder: str = "uploads"
    ) -> dict:
        """
        Upload a file to S3.
        
        Args:
            file_obj: File-like object to upload
            filename: Original filename
            folder: S3 folder/prefix
            
        Returns:
            dict with bucket, key, and url
        """
        s3 = self._get_client()
        s3_key = f"{folder}/{uuid4().hex[:8]}_{filename}"
        
        try:
            s3.upload_fileobj(
                file_obj,
                self.bucket_name,
                s3_key,
                ExtraArgs={
                    'ContentType': 'application/pdf',
                    'ServerSideEncryption': 'AES256'
                }
            )
            
            logger.info("Uploaded to S3: %s", s3_key)
            
            return {
                "bucket": self.bucket_name,
                "key": s3_key,
                "url": f"s3://{self.bucket_name}/{s3_key}"
            }
        except ClientError as e:
            logger.error("S3 upload failed: %s", e)
            raise
    
    def get_presigned_url(self, s3_key: str, expires_in: int = 3600) -> str:
        """
        Generate a presigned URL for temporary access.
        
        Args:
            s3_key: The S3 object key
            expires_in: URL expiration in seconds
            
        Returns:
            Presigned URL string
        """
        s3 = self._get_client()
        
        try:
            return s3.generate_presigned_url(
                'get_object',
                Params={'Bucket': self.bucket_name, 'Key': s3_key},
                ExpiresIn=expires_in
            )
        except ClientError as e:
            logger.error("Failed to generate presigned URL: %s", e)
            raise
    
    def delete_file(self, s3_key: str) -> bool:
        """Delete a file from S3."""
        s3 = self._get_client()
        
        try:
            s3.delete_object(Bucket=self.bucket_name, Key=s3_key)
            logger.info("Deleted from S3: %s", s3_key)
            return True
        except ClientError as e:
            logger.error("S3 delete failed: %s", e)
            raise
