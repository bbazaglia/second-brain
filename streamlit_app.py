"""
Second Brain - Streamlit UI
===========================
Simple UI for PDF ingestion, quiz generation, and spaced repetition review.
"""
import os
import re
import streamlit as st
import requests

# Configuration - use env var for Docker, fallback for local dev
API_URL = os.getenv("API_URL", "http://localhost:8000")

st.set_page_config(page_title="Second Brain", page_icon="🧠", layout="centered")
st.title("🧠 Second Brain")
st.caption("Learn smarter with AI-powered flashcards")

# Initialize session state
if "current_card" not in st.session_state:
    st.session_state.current_card = None
if "show_answer" not in st.session_state:
    st.session_state.show_answer = False
if "upload_in_progress" not in st.session_state:
    st.session_state.upload_in_progress = False
if "upload_job_id" not in st.session_state:
    st.session_state.upload_job_id = None
if "upload_filename" not in st.session_state:
    st.session_state.upload_filename = None
if "upload_start_time" not in st.session_state:
    st.session_state.upload_start_time = None


def reset_card_state():
    st.session_state.current_card = None
    st.session_state.show_answer = False


def parse_ai_response(content: str) -> tuple[str, str]:
    """
    Parse AI response to separate question from answer.
    
    Expected format:
    [STRATEGY]: ...
    [QUESTION]: ...
    [ANSWER]: ...
    """
    question = ""
    answer = ""
    
    # Try to extract [QUESTION] section
    question_match = re.search(r'\[QUESTION\]:\s*(.+?)(?=\[ANSWER\]|\Z)', content, re.DOTALL)
    if question_match:
        question = question_match.group(1).strip()
    
    # Try to extract [ANSWER] section
    answer_match = re.search(r'\[ANSWER\]:\s*(.+?)(?=\Z)', content, re.DOTALL)
    if answer_match:
        answer = answer_match.group(1).strip()
    
    # Fallback if parsing fails
    if not question:
        question = content
    if not answer:
        answer = "See the context above for the answer."
    
    return question, answer


# ==========================================
# SECTION 1: PDF UPLOAD
# ==========================================
st.header("📄 Upload PDF")

@st.fragment(run_every=3)
def poll_upload_status():
    """
    Polls status independently without blocking the rest of the app.
    Only reruns this fragment, not the whole page.
    """
    if st.session_state.upload_in_progress and st.session_state.upload_job_id:
        import time
        
        job_id = st.session_state.upload_job_id
        filename = st.session_state.upload_filename
        start_time = st.session_state.upload_start_time
        # Calculate client-side elapsed time
        elapsed = time.time() - start_time
        
        try:
            status_response = requests.get(f"{API_URL}/ingest/status/{job_id}", timeout=2)
            if status_response.status_code == 200:
                job_status = status_response.json()
                status = job_status['status']
                
                # FIX: Use client elapsed time while processing, backend time when done
                if status == 'processing':
                    duration = elapsed
                else:
                    duration = job_status.get('duration_seconds', elapsed)
                
                if status == 'completed':
                    # Upload complete - clear state and show success
                    st.session_state.upload_in_progress = False
                    st.session_state.upload_job_id = None
                    st.session_state.upload_filename = None
                    st.success(f"✅ **{filename}** processed successfully! ({duration:.1f}s)")
                    st.balloons()
                    # Trigger ONE full rerun to update the file list/UI state
                    st.rerun()
                    
                elif status in ('failed', 'timeout'):
                    # Upload failed - clear state and show error
                    st.session_state.upload_in_progress = False
                    st.session_state.upload_job_id = None
                    st.session_state.upload_filename = None
                    error_msg = job_status.get('error_message', 'Unknown error')
                    st.error(f"❌ **{filename}** failed: {error_msg}")
                    
                else:
                    # Still processing - show progress
                    minutes = int(duration // 60)
                    seconds = int(duration % 60)
                    time_str = f"{minutes}m {seconds}s" if minutes > 0 else f"{seconds}s"
                    
                    # Estimate progress: 60s typical, show 95% max until actually done
                    progress = min(duration / 60.0, 0.95)
                    
                    st.info(f"⏳ Processing **{filename}** - {time_str}")
                    st.progress(progress)
                    st.caption("✨ Processing in background. You can continue using the app!")
            else:
                st.warning(f"⏳ Processing **{filename}**...")
        except Exception:
            # Network error - keep waiting
            st.warning(f"⏳ Processing **{filename}** (connection unstable)...")

# Call the polling fragment
poll_upload_status()

# Only show upload UI if no upload is in progress
if not st.session_state.upload_in_progress:
    uploaded_file = st.file_uploader("Choose a PDF file", type="pdf")
    
    if uploaded_file is not None:
        if st.button("Upload & Process"):
            with st.spinner("Uploading to S3 and triggering Lambda..."):
                try:
                    files = {"file": (uploaded_file.name, uploaded_file, "application/pdf")}
                    response = requests.post(f"{API_URL}/ingest/pdf", files=files)
                    
                    if response.status_code == 200:
                        data = response.json()
                        st.session_state.upload_in_progress = True
                        st.session_state.upload_job_id = data['job_id']
                        st.session_state.upload_filename = data['filename']
                        import time
                        st.session_state.upload_start_time = time.time()
                        st.rerun()
                    else:
                        st.error(f"Error: {response.json().get('detail', 'Unknown error')}")
                except requests.exceptions.ConnectionError:
                    st.error("Cannot connect to API. Is the server running?")

# Show available PDFs button
col1, col2 = st.columns([1, 3])
with col1:
    if st.button("View Available PDFs"):
        try:
            response = requests.get(f"{API_URL}/ingest/documents")
            if response.status_code == 200:
                data = response.json()
                st.session_state.show_pdfs = True
                st.session_state.available_pdfs = data
                st.rerun()
        except requests.exceptions.ConnectionError:
            st.error("Cannot connect to API. Is the server running?")
        except Exception as e:
            st.error(f"Error fetching documents: {str(e)}")

# Display available PDFs if button was clicked
if st.session_state.get('show_pdfs', False) and st.session_state.get('available_pdfs'):
    data = st.session_state.available_pdfs
    st.subheader(f"📚 Available PDFs ({data['count']})")
    
    if data['count'] == 0:
        st.info("No PDFs have been indexed yet. Upload a PDF above to get started!")
    else:
        # Display as a table
        st.markdown("These documents are currently in your knowledge base:")
        
        for i, doc in enumerate(data['documents'], 1):
            col1, col2, col3, col4 = st.columns([3, 1, 1, 1])
            with col1:
                st.markdown(f"**{i}.** `{doc['filename']}`")
            with col2:
                st.caption(f"{doc['chunk_count']} chunks")
            with col3:
                if doc.get('download_url'):
                    st.markdown(f"[📥 Download]({doc['download_url']})")
                else:
                    st.caption("N/A")
            with col4:
                # Inline delete with popover confirmation
                with st.popover("🗑️", help=f"Delete {doc['filename']}"):
                    st.warning("⚠️ Delete this file?")
                    st.caption(f"**{doc['filename']}**")
                    st.caption("This will remove all chunks from your knowledge base and delete from S3.")
                    
                    col_a, col_b = st.columns(2)
                    with col_a:
                        if st.button("✅ Yes", key=f"confirm_delete_{doc['filename']}"):
                            try:
                                response = requests.delete(f"{API_URL}/ingest/documents/{doc['filename']}")
                                if response.status_code == 200:
                                    result = response.json()
                                    st.success(f"✅ Deleted {result['chunks_deleted']} chunks")
                                    # Refresh the list
                                    response = requests.get(f"{API_URL}/ingest/documents")
                                    if response.status_code == 200:
                                        st.session_state.available_pdfs = response.json()
                                    st.rerun()
                                else:
                                    try:
                                        error_detail = response.json().get('detail', 'Unknown error')
                                    except:
                                        error_detail = response.text or f"HTTP {response.status_code}"
                                    st.error(f"Error: {error_detail}")
                            except requests.exceptions.ConnectionError:
                                st.error("Cannot connect to API")
                            except Exception as e:
                                st.error(f"Error: {str(e)}")
                    with col_b:
                        if st.button("❌ No", key=f"cancel_delete_{doc['filename']}"):
                            st.rerun()
    
    # Add a button to hide the list
    if st.button("Hide PDF List"):
        st.session_state.show_pdfs = False
        st.rerun()

st.divider()

# ==========================================
# SECTION 2: GENERATE QUIZ
# ==========================================
st.header("🎯 Generate Quiz")

topic = st.text_input(
    "Search your knowledge base:",
    placeholder="e.g., machine learning, unit testing, LLM agents...",
    help="This searches your uploaded PDFs and generates a question from the matched content"
)

if st.button("Generate Question", disabled=not topic):
    with st.spinner("Generating question from your knowledge base..."):
        try:
            response = requests.post(
                f"{API_URL}/quiz",
                json={"current_topic": topic}
            )
            
            if response.status_code == 200:
                data = response.json()
                
                # Check if no relevant content was found
                if data.get("no_content"):
                    st.warning(data.get("warning", "No relevant content found"))
                    st.info("💡 **Suggestions:**\n"
                           "- Try a different topic that's in your knowledge base\n"
                           "- Upload documents about this topic first\n"
                           "- Lower the similarity threshold in your .env file")
                else:
                    question, answer = parse_ai_response(data["ai_response"])
                    st.session_state.current_card = {
                        "id": data["card_id"],
                        "topic": data["topic"],
                        "question": question,
                        "answer": answer,
                        "context": data.get("retrieved_context", []),
                        "warning": data.get("warning")
                    }
                    st.session_state.show_answer = False
                    st.rerun()
            else:
                try:
                    error_detail = response.json().get('detail', 'Unknown error')
                except (ValueError, requests.exceptions.JSONDecodeError):
                    error_detail = response.text or f"HTTP {response.status_code}"
                st.error(f"Error: {error_detail}")
        except requests.exceptions.ConnectionError:
            st.error("Cannot connect to API. Is the server running?")
        except Exception as e:
            st.error(f"Unexpected error: {str(e)}")

st.divider()

# ==========================================
# SECTION 3: REVIEW CARDS
# ==========================================
st.header("📝 Review")

# Initialize due cards list in session state
if 'due_cards' not in st.session_state:
    st.session_state.due_cards = []

# Load due cards button
col1, col2, col3 = st.columns([1, 1, 1])
with col1:
    if st.button("Load Due Cards"):
        try:
            response = requests.get(f"{API_URL}/cards", params={"limit": 50})
            if response.status_code == 200:
                data = response.json()
                if data["count"] > 0:
                    st.session_state.due_cards = data["cards"]
                    st.success(f"✅ Loaded {data['count']} card(s) ready for review")
                    st.rerun()
                else:
                    st.session_state.due_cards = []
                    st.info("No cards due for review! 🎉")
        except requests.exceptions.ConnectionError:
            st.error("Cannot connect to API. Is the server running?")

with col2:
    if st.session_state.due_cards:
        if st.button("Hide Due Cards"):
            st.session_state.due_cards = []
            st.rerun()

with col3:
    if st.session_state.current_card:
        if st.button("Clear Current Card"):
            reset_card_state()
            st.rerun()

# Display list of due cards
if st.session_state.due_cards:
    # Progress indicator
    total_cards = len(st.session_state.due_cards)
    st.subheader(f"📚 Due Cards ({total_cards})")
    
    # Simple list of clickable topics
    for i, card in enumerate(st.session_state.due_cards, 1):
        # Check if this is the current card
        is_current = (st.session_state.current_card and 
                     st.session_state.current_card.get('id') == card['id'])
        
        # Display as a simple clickable list item
        topic = card['topic'].strip()
        button_label = f"{'🎯' if is_current else '📌'} {topic}"
        button_type = "primary" if is_current else "secondary"
        
        if st.button(button_label, key=f"review_{card['id']}", use_container_width=True, type=button_type):
            question, answer = parse_ai_response(card["question"])
            st.session_state.current_card = {
                "id": card["id"],
                "topic": card["topic"],
                "question": question,
                "answer": answer
            }
            st.session_state.show_answer = False
            st.rerun()

# Display current card
if st.session_state.current_card:
    card = st.session_state.current_card
    
    st.markdown("### 🎯 Current Review")
    st.info(f"**Topic:** {card['topic']}")
    
    # Show warning if no relevant content was found
    if card.get("warning"):
        st.warning(card["warning"])
    
    # Show retrieved context (collapsible)
    if card.get("context"):
        with st.expander("📚 Retrieved from your knowledge base", expanded=False):
            for i, ctx in enumerate(card["context"], 1):
                score_text = f" (similarity: {ctx['score']})" if ctx.get('score') else ""
                metadata = ctx.get('metadata', {})
                source = metadata.get('filename', metadata.get('source', 'Unknown source'))
                st.caption(f"**Source {i}:** {source}{score_text}")
                st.markdown(f"> {ctx['text']}")
                st.divider()
    
    # Only show question/answer/rating if we have actual content
    # (card_id will be None if no content was found)
    if card.get("id"):
        # Show question only
        st.markdown("**Question:**")
        st.markdown(card["question"])
        
        # Show/Hide answer toggle
        if not st.session_state.show_answer:
            if st.button("🔍 Show Answer", type="secondary", use_container_width=True):
                st.session_state.show_answer = True
                st.rerun()
        else:
            # Now show the answer
            st.markdown("**Answer:**")
            st.success(card["answer"])
            st.info("💡 Rate how well you remembered below")
            
            # Rating buttons
            st.markdown("**How well did you remember?**")
            
            col1, col2, col3, col4 = st.columns(4)
            
            def submit_rating(rating: int):
                try:
                    response = requests.post(
                        f"{API_URL}/review",
                        json={"card_id": card["id"], "rating": rating}
                    )
                    if response.status_code == 200:
                        data = response.json()
                        st.success(f"Card rescheduled! Next review: {data['next_review'][:10]}")
                        reset_card_state()
                    else:
                        st.error(f"Error: {response.json().get('detail', 'Unknown error')}")
                except requests.exceptions.ConnectionError:
                    st.error("Cannot connect to API.")
            
            with col1:
                if st.button("1️⃣ Again", help="Completely forgot", use_container_width=True):
                    submit_rating(1)
                    # Remove card from due_cards list
                    if st.session_state.due_cards:
                        st.session_state.due_cards = [
                            c for c in st.session_state.due_cards 
                            if c['id'] != card['id']
                        ]
                    st.rerun()
            with col2:
                if st.button("2️⃣ Hard", help="Struggled to recall", use_container_width=True):
                    submit_rating(2)
                    # Remove card from due_cards list
                    if st.session_state.due_cards:
                        st.session_state.due_cards = [
                            c for c in st.session_state.due_cards 
                            if c['id'] != card['id']
                        ]
                    st.rerun()
            with col3:
                if st.button("3️⃣ Good", help="Recalled with effort", use_container_width=True):
                    submit_rating(3)
                    # Remove card from due_cards list
                    if st.session_state.due_cards:
                        st.session_state.due_cards = [
                            c for c in st.session_state.due_cards 
                            if c['id'] != card['id']
                        ]
                    st.rerun()
            with col4:
                if st.button("4️⃣ Easy", help="Instant recall", use_container_width=True):
                    submit_rating(4)
                    # Remove card from due_cards list
                    if st.session_state.due_cards:
                        st.session_state.due_cards = [
                            c for c in st.session_state.due_cards 
                            if c['id'] != card['id']
                        ]
                    st.rerun()
    else:
        # No content found - show helpful message
        st.info("💡 **What to do next:**\n"
               "- Try searching for a different topic\n"
               "- Upload documents about this topic via the 'Upload PDF' section above\n"
               "- If you want looser matching, add `SIMILARITY_CUTOFF=0.3` to your `.env` file")

# Footer
st.divider()
st.caption("Built with Streamlit + FastAPI + LlamaIndex + Supabase")
