import streamlit as st
import requests
import pandas as pd
import json

# --- Configuration ---
API_BASE_URL = "http://127.0.0.1:8000"

st.set_page_config(page_title="Free Form CRM", layout="wide")
st.title("💎 CRM: AI Notes Tool")

# --- Sidebar: Identity ---
with st.sidebar:
    st.header("🕵️‍♂️ Rep Identity")
    # Replace the value below with your REAL user ID from Supabase
    user_id = st.text_input(
        "Your User ID", 
        value="de722731-aa5d-4ba0-8d85-66c4776dcadd", 
        help="Simulates which rep is logged in."
    )
    
    st.markdown("---")
    st.info("💡 **Tip:** Try searching for concepts like 'high budget' or 'security concerns' even if you didn't type those exact words!")

# --- Main Layout ---
col1, col2 = st.columns([1, 1])

# --- LEFT COLUMN: Capture ---
with col1:
    st.subheader("📞 Capture Call Notes")
    with st.form("input_form"):
        notes = st.text_area(
            "Type freely (shorthand, messy notes ok):", 
            height=200,
            placeholder="E.g. Just got off with Sarah from Acme. She's the VP of Eng. They are unhappy with Salesforce. Budget is tight, maybe 20k..."
        )
        submitted = st.form_submit_button("✨ Process with Opal AI")

        if submitted and notes:
            with st.spinner("Opal is parsing, merging, and embedding..."):
                try:
                    payload = {"notes": notes, "user_id": user_id}
                    response = requests.post(f"{API_BASE_URL}/parse", json=payload)
                    
                    if response.status_code == 200:
                        data = response.json()
                        action = data.get("action", "processed")
                        st.success(f"Success! Record {action}.")
                    else:
                        st.error(f"Error: {response.text}")
                except Exception as e:
                    st.error(f"Connection failed: {e}")

# --- RIGHT COLUMN: View & Search ---
with col2:
    # We use Tabs to switch between the Standard List and the Semantic Search
    tab_view, tab_search = st.tabs(["🗂️ Recent List", "🔍 Ask Opal (RAG)"])
    
    # --- TAB 1: Standard List (The code you already had) ---
    with tab_view:
        if st.button("Refresh List", key="refresh_list"):
            st.rerun()

        try:
            res = requests.get(f"{API_BASE_URL}/prospects?user_id={user_id}")
            if res.status_code == 200:
                prospects = res.json()
                if not prospects:
                    st.info("No records found.")
                
                # Sort by newest
                prospects.sort(key=lambda x: x.get("updated_at", ""), reverse=True)

                for p in prospects:
                    profile = p.get("profile_data", {})
                    contact = profile.get("contact", {})
                    card_title = f"👤 {contact.get('name', 'Unknown')} | 🏢 {contact.get('company', 'Unknown Org')}"
                    
                    with st.expander(card_title, expanded=False):
                        # Metrics
                        m1, m2, m3 = st.columns(3)
                        intel = profile.get("calculated_intelligence", {})
                        m1.metric("Score", intel.get("lead_score", {}).get("value", "N/A"))
                        m2.metric("Stage", intel.get("buying_stage", {}).get("value", "N/A"))
                        m3.metric("Urgency", intel.get("urgency", {}).get("value", "N/A"))
                        
                        st.markdown("---")
                        st.write(profile.get("embedding_summary", "No summary."))
                        st.json(profile) # Raw data
            else:
                st.error("Failed to load records.")
        except Exception as e:
            st.error(f"Connection error: {e}")

    # --- TAB 2: The New Semantic Search ---
    with tab_search:
        st.subheader("Semantic Search")
        query = st.text_input("Ask a question about your leads:", placeholder="e.g. Who has a budget over $50k?")
        
        if st.button("Search", key="search_btn") and query:
            with st.spinner(f"Searching database vector index for '{query}'..."):
                try:
                    # This connects to your new @app.post("/search") endpoint
                    search_payload = {"query": query, "user_id": user_id, "limit": 5}
                    res = requests.post(f"{API_BASE_URL}/search", json=search_payload)
                    
                    if res.status_code == 200:
                        results = res.json()
                        if not results:
                            st.warning("No matching records found.")
                        
                        for match in results:
                            # Display Relevance Score
                            score_pct = int(match['score'] * 100)
                            st.markdown(f"### {match['name']} ({match['company']})")
                            st.progress(match['score'], text=f"Relevance Match: {score_pct}%")
                            
                            st.info(match['summary'])
                            
                            with st.expander("See Full Profile"):
                                st.json(match['full_profile'])
                            st.markdown("---")
                    else:
                        st.error(f"Search failed: {res.text}")
                except Exception as e:
                    st.error(f"Connection error: {e}")