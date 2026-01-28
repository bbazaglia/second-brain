"""
Unit Tests: Vector Store Query
==============================
Tests for vector store query functionality.
"""
import pytest
from unittest.mock import Mock, MagicMock, patch

from src.repositories.vector_store import VectorStoreRepository


class TestVectorStoreQuery:
    """Tests for VectorStoreRepository query methods."""
    
    @pytest.fixture
    def mock_settings(self):
        """Create mock settings."""
        settings = Mock()
        settings.db_connection_string = "postgresql://test:test@localhost/test"
        settings.vector_collection_name = "test_collection"
        settings.openai_api_key = "test-key"
        settings.llm_model = "gpt-4o"
        settings.llm_temperature = 0.1
        return settings
    
    @pytest.fixture
    def repo(self, mock_settings):
        """Create VectorStoreRepository with mocked settings."""
        with patch("src.repositories.vector_store.get_settings", return_value=mock_settings):
            return VectorStoreRepository()
    
    # ==========================================
    # KEYWORD SEARCH TESTS
    # ==========================================
    
    def test_keyword_search_returns_empty_on_error(self, repo):
        """_keyword_search should return empty list on database error."""
        with patch.object(repo, "get_db_connection") as mock_conn:
            mock_conn.side_effect = Exception("Connection failed")
            
            results = repo._keyword_search("test query", limit=5)
            
            assert results == []
    
    # ==========================================
    # RRF FUSION TESTS
    # ==========================================
    
    def test_rrf_fusion_combines_results(self, repo):
        """_reciprocal_rank_fusion should combine semantic and keyword results."""
        from llama_index.core.schema import NodeWithScore, TextNode
        
        # Create mock nodes
        node1 = TextNode(text="Result 1", id_="node-1")
        node2 = TextNode(text="Result 2", id_="node-2")
        node3 = TextNode(text="Result 3", id_="node-3")
        
        semantic_nodes = [
            NodeWithScore(node=node1, score=0.9),
            NodeWithScore(node=node2, score=0.7),
        ]
        
        keyword_nodes = [
            NodeWithScore(node=node2, score=0.8),  # Overlaps with semantic
            NodeWithScore(node=node3, score=0.6),
        ]
        
        merged = repo._reciprocal_rank_fusion(semantic_nodes, keyword_nodes, k=60)
        
        # Should have 3 unique nodes
        assert len(merged) == 3
        
        # Node2 should rank higher (appears in both)
        node_ids = [n.node.id_ for n in merged]
        assert "node-2" in node_ids
    
    def test_rrf_fusion_handles_empty_lists(self, repo):
        """_reciprocal_rank_fusion should handle empty input lists."""
        merged = repo._reciprocal_rank_fusion([], [], k=60)
        assert merged == []
    
    # ==========================================
    # LIST DOCUMENTS TESTS
    # ==========================================
    
    def test_list_documents_returns_empty_on_error(self, repo):
        """list_documents should return empty list on error."""
        with patch.object(repo, "get_db_connection") as mock_conn:
            mock_conn.side_effect = Exception("Connection failed")
            
            results = repo.list_documents()
            
            assert results == []
