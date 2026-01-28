"""
Vector Store Repository
=======================
Handles all Supabase pgvector operations.
Refactored to use Connection Pooling for scalability.
"""
import json
import logging
from contextlib import contextmanager
from typing import Generator, Any

import psycopg2
from psycopg2.pool import SimpleConnectionPool

from llama_index.core import VectorStoreIndex
from llama_index.core import Settings as LlamaSettings
from llama_index.vector_stores.supabase import SupabaseVectorStore
from llama_index.llms.openai import OpenAI
from llama_index.embeddings.openai import OpenAIEmbedding

from src.core.config import get_settings

logger = logging.getLogger(__name__)

# --- GLOBAL SINGLETON POOL ---
# Initialize as None. Will be created on first use.
_pool: SimpleConnectionPool | None = None


def _get_pool() -> SimpleConnectionPool:
    """
    Get or create the global connection pool.
    
    This singleton pattern ensures only one pool exists for the application's lifetime,
    preventing connection exhaustion and improving performance.
    
    Pool configuration:
    - minconn=1: Start with one connection, create more as needed
    - maxconn=20: Safe limit for Supabase free/pro tiers (~60 total connection limit)
    """
    global _pool
    if _pool is None:
        settings = get_settings()
        logger.info("Initializing global database connection pool (maxconn=20)...")
        _pool = SimpleConnectionPool(
            minconn=1,
            maxconn=20,
            dsn=settings.db_connection_string
        )
    return _pool


class VectorStoreRepository:
    """Repository for vector database operations."""
    
    def __init__(self):
        self._config = get_settings()
        self._store: SupabaseVectorStore | None = None
    
    @contextmanager
    def get_db_connection(self) -> Generator[Any, None, None]:
        """
        Context manager to get a connection from the pool and ensure it's returned.
        
        Usage:
            with self.get_db_connection() as conn:
                cursor = conn.cursor()
                cursor.execute("SELECT ...")
                # Connection automatically returned to pool on exit
        """
        pool = _get_pool()
        conn = pool.getconn()
        try:
            yield conn
        finally:
            pool.putconn(conn)
    
    def _get_store(self) -> SupabaseVectorStore:
        """Get or create vector store connection."""
        if self._store is None:
            self._store = SupabaseVectorStore(
                postgres_connection_string=self._config.db_connection_string,
                collection_name=self._config.vector_collection_name
            )
        return self._store
    
    def configure_llm(self) -> None:
        """Configure LlamaIndex LLM and embedding model settings."""
        # Configure LLM for text generation
        LlamaSettings.llm = OpenAI(
            model=self._config.llm_model,
            temperature=self._config.llm_temperature
        )
        
        LlamaSettings.embed_model = OpenAIEmbedding(
            model="text-embedding-3-small",
            api_key=self._config.openai_api_key
        )
        
        logger.info("Configured LLM: %s", self._config.llm_model)
        logger.info("Configured embeddings: text-embedding-3-small")
    
    def query(self, query_text: str, prompt_template, top_k: int = 1, similarity_cutoff: float = 0.5):
        """
        Query vector store using Hybrid Search (Semantic + Keyword).
        
        Args:
            query_text: The query string
            prompt_template: The prompt template to use
            top_k: Number of top results to retrieve
            similarity_cutoff: Minimum similarity score (0-1). Results below this are filtered out.
        """
        store = self._get_store()
        index = VectorStoreIndex.from_vector_store(vector_store=store)
        
        logger.info(
            "Hybrid querying '%s' with top_k=%d, similarity_cutoff=%.2f",
            query_text, top_k, similarity_cutoff
        )
        
        # Step 1: Semantic Search (get more candidates for reranking)
        query_engine_semantic = index.as_query_engine(
            text_qa_template=prompt_template,
            similarity_top_k=top_k * 5
        )
        semantic_response = query_engine_semantic.query(query_text)
        
        # Step 2: Keyword Search using PostgreSQL full-text search
        keyword_nodes = self._keyword_search(query_text, limit=top_k * 5)
        
        # Step 3: Merge and rerank using RRF (Reciprocal Rank Fusion)
        merged_nodes = self._reciprocal_rank_fusion(
            semantic_nodes=semantic_response.source_nodes,
            keyword_nodes=keyword_nodes,
            k=60  # Standard RRF constant
        )
        
        # Log scores for debugging
        if merged_nodes:
            logger.info("Hybrid search results for '%s':", query_text)
            for i, node in enumerate(merged_nodes[:5], 1):
                score = node.score if node.score else 0
                filename = node.node.metadata.get('filename', 'Unknown')
                logger.info(
                    "  %d. RRF Score: %.3f | File: %s | Text: %s...",
                    i, score, filename, node.node.text[:50]
                )
        else:
            logger.warning("No results found for query: '%s'", query_text)
        
        # Step 4: Apply hybrid filtering (semantic + keyword presence)
        # If a node appears in BOTH semantic AND keyword results: use lower threshold
        # If only semantic: use the configured threshold
        # This ensures keyword matches aren't filtered out due to low semantic scores
        
        # Build maps
        semantic_score_map = {
            node.node.id_: node.score 
            for node in semantic_response.source_nodes
            if node.score is not None
        }
        keyword_node_ids = {node.node.id_ for node in keyword_nodes}
        
        logger.info("Built semantic score map with %d entries", len(semantic_score_map))
        logger.info("Keyword search found %d node IDs", len(keyword_node_ids))
        
        hybrid_threshold = max(0.40, similarity_cutoff - 0.20)
        
        if merged_nodes:
            filtered_nodes = []
            for i, node in enumerate(merged_nodes[:top_k]):
                node_id = node.node.id_
                semantic_score = semantic_score_map.get(node_id, 0.0)
                in_keyword_results = node_id in keyword_node_ids
                filename = node.node.metadata.get('filename', 'Unknown')
                
                # Determine which threshold to use
                if in_keyword_results and semantic_score > 0:
                    # Hybrid match: both semantic and keyword found it
                    threshold_to_use = hybrid_threshold
                    match_type = "hybrid"
                else:
                    # Semantic-only: stricter threshold
                    threshold_to_use = similarity_cutoff
                    match_type = "semantic-only"
                
                passes = semantic_score >= threshold_to_use
                
                logger.info(
                    "Node %d: %s match, semantic=%.3f, threshold=%.2f, pass=%s | %s",
                    i+1, match_type, semantic_score, threshold_to_use, passes, filename
                )
                
                if passes:
                    # Replace RRF score with semantic score for display
                    node.score = semantic_score
                    filtered_nodes.append(node)
                else:
                    logger.info("  -> FILTERED OUT (%.3f < %.2f)", semantic_score, threshold_to_use)
                    
            logger.info("Filtered %d/%d results (hybrid_threshold=%.2f, semantic_threshold=%.2f)",
                       len(filtered_nodes), len(merged_nodes[:top_k]), hybrid_threshold, similarity_cutoff)
        else:
            filtered_nodes = []
            logger.warning("No merged nodes to filter!")
        
        # Step 5: Create response with filtered nodes
        from llama_index.core.response_synthesizers import get_response_synthesizer
        response_synthesizer = get_response_synthesizer(text_qa_template=prompt_template)
        
        if filtered_nodes:
            response = response_synthesizer.synthesize(
                query=query_text,
                nodes=filtered_nodes
            )
            response.source_nodes = filtered_nodes
        else:
            from llama_index.core.response import Response
            response = Response(response="No relevant content found", source_nodes=[])
        
        return response
    
    def _keyword_search(self, query_text: str, limit: int = 10) -> list:
        """
        Perform keyword search using PostgreSQL full-text search.
        
        Args:
            query_text: The search query
            limit: Maximum number of results
            
        Returns:
            List of NodeWithScore objects from keyword matches
        """
        from llama_index.core.schema import NodeWithScore, TextNode
        
        try:
            with self.get_db_connection() as conn:
                with conn.cursor() as cursor:
                    table_name = f"vecs.{self._config.vector_collection_name}"
                    
                    query = f"""
                        SELECT 
                            id,
                            metadata->>'_node_content' as text,
                            metadata,
                            ts_rank(
                                to_tsvector('english', metadata->>'_node_content'), 
                                plainto_tsquery('english', %s)
                            ) as rank
                        FROM {table_name}
                        WHERE metadata->>'_node_content' IS NOT NULL
                          AND to_tsvector('english', metadata->>'_node_content') @@ plainto_tsquery('english', %s)
                        ORDER BY rank DESC
                        LIMIT %s;
                    """
                    
                    cursor.execute(query, (query_text, query_text, limit))
                    results = cursor.fetchall()
            
            nodes = []
            for row in results:
                node = TextNode(
                    text=row[1] or "",
                    metadata=row[2] or {},
                    id_=str(row[0])
                )
                # Use rank as score (will be combined with semantic score via RRF)
                nodes.append(NodeWithScore(node=node, score=float(row[3])))
            
            logger.info("Keyword search found %d results for '%s'", len(nodes), query_text)
            return nodes
            
        except Exception as e:
            logger.warning("Keyword search failed: %s. Falling back to semantic only.", e)
            return []
    
    def _reciprocal_rank_fusion(
        self, 
        semantic_nodes: list,
        keyword_nodes: list,
        k: int = 60
    ) -> list:
        """
        Combine semantic and keyword search results using Reciprocal Rank Fusion.
        
        RRF Score = sum(1 / (k + rank)) for each search method
        
        Args:
            semantic_nodes: Results from semantic search
            keyword_nodes: Results from keyword search
            k: RRF constant (default 60 is standard)
            
        Returns:
            Merged and ranked list of NodeWithScore objects
        """
        from llama_index.core.schema import NodeWithScore
        
        # Build rank maps: node_id -> rank
        semantic_ranks = {
            node.node.id_: idx + 1 
            for idx, node in enumerate(semantic_nodes)
        }
        keyword_ranks = {
            node.node.id_: idx + 1 
            for idx, node in enumerate(keyword_nodes)
        }
        
        logger.info("RRF: %d semantic ranks, %d keyword ranks", 
                   len(semantic_ranks), len(keyword_ranks))
        
        # Collect all unique nodes
        all_nodes_map = {}
        for node in semantic_nodes:
            node_id = node.node.id_
            if not node_id:
                logger.warning("Semantic node has no ID! Creating temporary ID")
                node_id = f"semantic_{len(all_nodes_map)}"
                node.node.id_ = node_id
            all_nodes_map[node_id] = node.node
            
        for node in keyword_nodes:
            node_id = node.node.id_
            if not node_id:
                logger.warning("Keyword node has no ID! Creating temporary ID")
                node_id = f"keyword_{len(all_nodes_map)}"
                node.node.id_ = node_id
            if node_id not in all_nodes_map:
                all_nodes_map[node_id] = node.node
        
        rrf_scores = {}
        for node_id in all_nodes_map.keys():
            rrf_score = 0.0
            
            if node_id in semantic_ranks:
                rrf_score += 1.0 / (k + semantic_ranks[node_id])
            
            if node_id in keyword_ranks:
                rrf_score += 1.0 / (k + keyword_ranks[node_id])
            
            rrf_scores[node_id] = rrf_score
        
        sorted_node_ids = sorted(rrf_scores.keys(), key=lambda x: rrf_scores[x], reverse=True)
        
        merged_nodes = [
            NodeWithScore(node=all_nodes_map[node_id], score=rrf_scores[node_id])
            for node_id in sorted_node_ids
        ]
        
        logger.info("RRF merged %d semantic + %d keyword = %d unique results",
                   len(semantic_nodes), len(keyword_nodes), len(merged_nodes))
        
        return merged_nodes
    
    def list_documents(self) -> list[dict[str, any]]:
        """
        Get list of all unique documents in the vector store.
        Uses pooled connection for scalability.
        
        Returns:
            List of dicts with filename, chunk count, and S3 info
        """
        try:
            with self.get_db_connection() as conn:
                with conn.cursor() as cursor:
                    table_name = f"vecs.{self._config.vector_collection_name}"
                    
                    query = f"""
                        SELECT 
                            metadata->>'filename' as filename,
                            COUNT(*) as chunk_count,
                            MAX(metadata->>'s3_bucket') as s3_bucket,
                            MAX(metadata->>'s3_key') as s3_key
                        FROM {table_name}
                        WHERE metadata->>'filename' IS NOT NULL
                        GROUP BY metadata->>'filename'
                        ORDER BY filename;
                    """
                    
                    cursor.execute(query)
                    results = cursor.fetchall()
            
            documents = [
                {
                    "filename": row[0],
                    "chunk_count": row[1],
                    "s3_bucket": row[2],
                    "s3_key": row[3]
                }
                for row in results
            ]
            
            logger.info("Found %d unique documents in vector store", len(documents))
            return documents
            
        except Exception as e:
            logger.error("Error listing documents: %s", e)
            # Return empty list instead of raising, for better UX
            return []
    
    def delete_document_by_filename(self, filename: str) -> int:
        """
        Delete all chunks for a specific document by filename.
        Uses pooled connection for scalability.
        
        Args:
            filename: The filename to delete
            
        Returns:
            Number of chunks deleted
        """
        try:
            # Use pooled connection
            with self.get_db_connection() as conn:
                with conn.cursor() as cursor:
                    table_name = f"vecs.{self._config.vector_collection_name}"
                    
                    # Delete all rows where metadata->>'filename' matches
                    query = f"""
                        DELETE FROM {table_name}
                        WHERE metadata->>'filename' = %s
                        RETURNING id;
                    """
                    
                    cursor.execute(query, (filename,))
                    deleted_count = cursor.rowcount
                    conn.commit()  # Important: Commit transaction
            
            # Connection automatically returned to pool here
            
            logger.info("Deleted %d chunks for document: %s", deleted_count, filename)
            return deleted_count
            
        except Exception as e:
            logger.error("Error deleting document %s: %s", filename, e)
            raise
    
    def hybrid_query(
        self, 
        query_text: str, 
        top_k: int = 5,
        semantic_weight: float = 1.0,
        fulltext_weight: float = 1.0,
        min_score: float = 0.0
    ) -> list[dict]:
        """
        Perform hybrid search combining vector similarity + full-text search.
        
        Uses Reciprocal Rank Fusion (RRF) to combine rankings from both methods.
        This solves the "spaghetti problem" where pure vector search returns
        semantically similar but keyword-irrelevant results.
        
        Args:
            query_text: The search query
            top_k: Number of results to return
            semantic_weight: Weight for vector similarity (default 1.0)
            fulltext_weight: Weight for full-text matching (default 1.0)
            min_score: Minimum combined score threshold (default 0.0)
            
        Returns:
            List of dicts with id, text, metadata, similarity, text_rank, combined_score
        """
        # Generate query embedding using the configured model
        query_embedding = LlamaSettings.embed_model.get_text_embedding(query_text)
        
        logger.info(
            "Hybrid search for '%s' (top_k=%d, semantic=%.1f, fulltext=%.1f)",
            query_text, top_k, semantic_weight, fulltext_weight
        )
        
        try:
            with self.get_db_connection() as conn:
                with conn.cursor() as cursor:
                    # Call the hybrid_search PostgreSQL function
                    # The function uses RRF to combine vector + text rankings
                    query = """
                        SELECT 
                            id,
                            metadata,
                            similarity,
                            text_rank,
                            combined_score
                        FROM hybrid_search(
                            %s::vector(1536),
                            %s,
                            %s,
                            %s,
                            %s
                        )
                        WHERE combined_score >= %s;
                    """
                    
                    # Format embedding as PostgreSQL vector string
                    embedding_str = '[' + ','.join(str(x) for x in query_embedding) + ']'
                    
                    cursor.execute(query, (
                        embedding_str,
                        query_text,
                        top_k,
                        fulltext_weight,
                        semantic_weight,
                        min_score
                    ))
                    
                    results = cursor.fetchall()
            
            # Transform results into structured format
            output = []
            for row in results:
                id_, metadata, similarity, text_rank, combined_score = row
                
                # Extract text from metadata
                # LlamaIndex stores _node_content as a JSON STRING containing the node
                # The actual text is in the 'text' field inside that JSON
                text = ''
                if metadata:
                    node_content = metadata.get('_node_content', '')
                    if node_content:
                        try:
                            node_data = json.loads(node_content)
                            text = node_data.get('text', '')
                        except (json.JSONDecodeError, TypeError):
                            text = node_content  # Fallback to raw content
                
                filename = metadata.get('filename', 'Unknown') if metadata else 'Unknown'
                
                output.append({
                    'id': id_,
                    'text': text,
                    'filename': filename,
                    'metadata': metadata,
                    'similarity': round(similarity, 4) if similarity else 0,
                    'text_rank': round(text_rank, 4) if text_rank else 0,
                    'combined_score': round(combined_score, 4) if combined_score else 0
                })
                
                logger.info(
                    "  → %s | sim=%.3f | text=%.3f | combined=%.4f",
                    filename[:30], similarity or 0, text_rank or 0, combined_score or 0
                )
            
            if not output:
                logger.warning("Hybrid search returned no results for '%s'", query_text)
            
            return output
            
        except Exception as e:
            logger.error("Hybrid search failed: %s", e)
            # Fallback to pure vector search if hybrid fails (e.g., tsvector not set up)
            logger.info("Falling back to pure vector search...")
            return self._fallback_vector_search(query_text, top_k)
    
    def _fallback_vector_search(self, query_text: str, top_k: int) -> list[dict]:
        """Fallback to pure vector search if hybrid search fails."""
        query_embedding = LlamaSettings.embed_model.get_text_embedding(query_text)
        
        try:
            with self.get_db_connection() as conn:
                with conn.cursor() as cursor:
                    table_name = f"vecs.{self._config.vector_collection_name}"
                    embedding_str = '[' + ','.join(str(x) for x in query_embedding) + ']'
                    
                    query = f"""
                        SELECT 
                            id,
                            metadata,
                            1 - (vec <=> %s::vector(1536)) as similarity
                        FROM {table_name}
                        ORDER BY vec <=> %s::vector(1536)
                        LIMIT %s;
                    """
                    
                    cursor.execute(query, (embedding_str, embedding_str, top_k))
                    results = cursor.fetchall()
            
            output = []
            for row in results:
                id_, metadata, similarity = row
                
                # Extract text from nested JSON in _node_content
                text = ''
                if metadata:
                    node_content = metadata.get('_node_content', '')
                    if node_content:
                        try:
                            node_data = json.loads(node_content)
                            text = node_data.get('text', '')
                        except (json.JSONDecodeError, TypeError):
                            text = node_content
                
                filename = metadata.get('filename', 'Unknown') if metadata else 'Unknown'
                
                output.append({
                    'id': id_,
                    'text': text,
                    'filename': filename,
                    'metadata': metadata,
                    'similarity': round(similarity, 4) if similarity else 0,
                    'text_rank': 0,
                    'combined_score': round(similarity, 4) if similarity else 0
                })
            
            return output
            
        except Exception as e:
            logger.error("Fallback vector search also failed: %s", e)
            return []
