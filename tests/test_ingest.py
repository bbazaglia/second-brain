"""
Unit Tests: Ingestion Service
=============================
Tests for PDF ingestion functionality.
"""
import pytest
from unittest.mock import Mock, MagicMock
from io import BytesIO

from src.services.ingestion import IngestionService


class TestIngestionService:
    """Tests for IngestionService."""
    
    @pytest.fixture
    def mock_config(self):
        """Create mock config."""
        config = Mock()
        config.aws_region = "us-east-1"
        config.lambda_function_name = "test-lambda"
        return config
    
    @pytest.fixture
    def mock_s3_repo(self):
        """Create mock S3 repository."""
        repo = Mock()
        repo.bucket_name = "test-bucket"
        repo.upload_file.return_value = {
            "bucket": "test-bucket",
            "key": "pdfs/abc123_test.pdf",
            "url": "s3://test-bucket/pdfs/abc123_test.pdf"
        }
        return repo
    
    @pytest.fixture
    def mock_doc_status_repo(self):
        """Create mock document status repository."""
        repo = Mock()
        repo.create_job.return_value = {
            "id": "job-123",
            "filename": "test.pdf",
            "status": "processing"
        }
        return repo
    
    @pytest.fixture
    def service(self, mock_config, mock_s3_repo, mock_doc_status_repo):
        """Create IngestionService with mocked dependencies."""
        return IngestionService(mock_config, mock_s3_repo, mock_doc_status_repo)
    
    # ==========================================
    # INGESTION TESTS
    # ==========================================
    
    def test_ingest_pdf_creates_job_record(self, service, mock_doc_status_repo):
        """ingest_pdf should create a job record first."""
        file_obj = BytesIO(b"fake pdf content")
        
        with pytest.raises(Exception):
            # Will fail at Lambda invocation (not mocked), but job should be created
            service.ingest_pdf(file_obj, "test.pdf", 1000)
        
        mock_doc_status_repo.create_job.assert_called_once()
        call_kwargs = mock_doc_status_repo.create_job.call_args[1]
        assert call_kwargs["filename"] == "test.pdf"
        assert call_kwargs["status"] == "processing"
    
    def test_ingest_pdf_uploads_to_s3(self, service, mock_s3_repo, mock_doc_status_repo, mocker):
        """ingest_pdf should upload file to S3."""
        # Mock boto3 Lambda client
        mock_lambda = MagicMock()
        mock_lambda.invoke.return_value = {"StatusCode": 202}
        mocker.patch("boto3.client", return_value=mock_lambda)
        
        file_obj = BytesIO(b"fake pdf content")
        result = service.ingest_pdf(file_obj, "test.pdf", 1000)
        
        mock_s3_repo.upload_file.assert_called_once()
        assert result["status"] == "processing"
        assert result["job_id"] == "job-123"
    
    def test_ingest_pdf_returns_job_id(self, service, mock_doc_status_repo, mocker):
        """ingest_pdf should return job_id for status tracking."""
        mock_lambda = MagicMock()
        mock_lambda.invoke.return_value = {"StatusCode": 202}
        mocker.patch("boto3.client", return_value=mock_lambda)
        
        file_obj = BytesIO(b"fake pdf content")
        result = service.ingest_pdf(file_obj, "test.pdf", 1000)
        
        assert "job_id" in result
        assert result["job_id"] == "job-123"
    
    def test_ingest_pdf_marks_failed_on_error(self, service, mock_s3_repo, mock_doc_status_repo):
        """ingest_pdf should mark job as failed if S3 upload fails."""
        mock_s3_repo.upload_file.side_effect = Exception("S3 error")
        
        file_obj = BytesIO(b"fake pdf content")
        
        with pytest.raises(Exception, match="S3 error"):
            service.ingest_pdf(file_obj, "test.pdf", 1000)
        
        # Job should be marked as failed
        mock_doc_status_repo.update_job.assert_called()
        call_kwargs = mock_doc_status_repo.update_job.call_args[1]
        assert call_kwargs["status"] == "failed"
