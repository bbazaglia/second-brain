"""
Configuration Module
====================
Centralizes all environment variables and settings.
Fails fast if required variables are missing.
"""
import os
from functools import lru_cache
from dotenv import load_dotenv

load_dotenv()


class Settings:
    """Application settings loaded from environment variables."""
    
    def __init__(self):
        self.supabase_url: str = self._require("SUPABASE_URL")
        self.supabase_key: str = self._require("SUPABASE_KEY")
        self.db_connection_string: str = self._clean_conn_string(
            self._require("DB_CONNECTION_STRING")
        )
        self.openai_api_key: str = self._require("OPENAI_API_KEY")
        
        self.aws_access_key_id: str | None = os.getenv("AWS_ACCESS_KEY_ID")
        self.aws_secret_access_key: str | None = os.getenv("AWS_SECRET_ACCESS_KEY")
        self.aws_region: str = os.getenv("AWS_REGION", "us-east-1")
        self.s3_bucket_name: str | None = os.getenv("S3_BUCKET_NAME")
        self.lambda_function_name: str = os.getenv(
            "LAMBDA_FUNCTION_NAME", "second-brain-pdf-processor"
        )
        
        self.max_topic_length: int = 500
        
        self.llm_model: str = os.getenv("LLM_MODEL", "gpt-4o")
        self.llm_temperature: float = float(os.getenv("LLM_TEMPERATURE", "0.1"))
        
        self.vector_collection_name: str = os.getenv(
            "VECTOR_COLLECTION_NAME", "second_brain"
        )
        self.similarity_cutoff: float = float(os.getenv(
            "SIMILARITY_CUTOFF", "0.3"
        ))
        
        self.use_hybrid_search: bool = os.getenv(
            "USE_HYBRID_SEARCH", "true"
        ).lower() in ("true", "1", "yes")
        self.semantic_weight: float = float(os.getenv("SEMANTIC_WEIGHT", "1.0"))
        self.fulltext_weight: float = float(os.getenv("FULLTEXT_WEIGHT", "1.0"))
    
    @staticmethod
    def _require(key: str) -> str:
        """Get required environment variable or raise error."""
        value = os.getenv(key)
        if not value:
            raise ValueError(f"Missing required environment variable: {key}")
        return value
    
    @staticmethod
    def _clean_conn_string(conn_str: str) -> str:
        """
        Remove query parameters from connection string.
        Supabase pooler strings include '?pgbouncer=true' which psycopg2 doesn't understand.
        """
        if '?' in conn_str:
            return conn_str.split('?')[0]
        return conn_str
    
    @property
    def aws_configured(self) -> bool:
        """Check if AWS credentials are configured."""
        return bool(
            self.aws_access_key_id 
            and self.aws_secret_access_key 
            and self.s3_bucket_name
        )


@lru_cache
def get_settings() -> Settings:
    """
    Get cached settings instance.
    Using lru_cache ensures settings are loaded only once.
    """
    return Settings()
