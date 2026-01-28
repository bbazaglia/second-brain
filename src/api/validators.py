"""
API Validators
==============
Validation helpers for API requests.
"""
from fastapi import UploadFile, HTTPException, Request

# File size limits
MAX_FILE_SIZE_MB = 10
MAX_FILE_SIZE_BYTES = MAX_FILE_SIZE_MB * 1024 * 1024  # 10MB


def check_content_length(request: Request) -> None:
    """
    Validate Content-Length header to reject oversized uploads early.
    
    Args:
        request: FastAPI Request object
        
    Raises:
        HTTPException: If Content-Length exceeds the maximum allowed size
    """
    content_length = request.headers.get("content-length")
    if content_length:
        try:
            size = int(content_length)
            if size > MAX_FILE_SIZE_BYTES:
                raise HTTPException(
                    status_code=413,
                    detail=f"File too large. Maximum size is {MAX_FILE_SIZE_MB}MB."
                )
        except ValueError:
            pass  # Invalid content-length header, let the upload proceed


async def validate_pdf_upload(file: UploadFile) -> int:
    """
    Validate a PDF file upload.
    
    Args:
        file: FastAPI UploadFile object
        
    Returns:
        File size in bytes
        
    Raises:
        HTTPException: If validation fails (wrong type, empty, or too large)
    """
    if not file.filename or not file.filename.lower().endswith('.pdf'):
        raise HTTPException(
            status_code=400,
            detail="Invalid file type. Only PDF files are accepted."
        )
    
    file.file.seek(0, 2)
    file_size = file.file.tell()
    file.file.seek(0)
    
    if file_size == 0:
        raise HTTPException(
            status_code=400,
            detail="Empty file uploaded."
        )
    
    if file_size > MAX_FILE_SIZE_BYTES:
        raise HTTPException(
            status_code=413,
            detail=f"File too large. Maximum size is {MAX_FILE_SIZE_MB}MB, got {file_size / 1024 / 1024:.1f}MB."
        )
    
    return file_size
