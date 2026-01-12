from fastapi import FastAPI, HTTPException
from pydantic import BaseModel
from config import supabase, gemini_model, embedding_model
import google.generativeai as genai
import json
from datetime import datetime

app = FastAPI(title="Freeform CRM API")

class CallInput(BaseModel):
    notes: str
    user_id: str = "test-user"  # Will come from auth later

# Your validated parsing prompt
# --- REPLACE YOUR OLD PROMPT WITH THIS ---

PARSING_PROMPT = """
You are an AI-native CRM parser. Parse the following sales call notes into structured JSON.

CONTEXT:
This powers a next-generation CRM with vector database storage and RAG retrieval.
The system adapts to the rep. New topics create new fields. 
Data accumulates over time. Each entry adds to or updates the prospect record.

INPUT:
1. EXISTING_PROFILE: The current JSON data we have on this prospect (if any).
2. NEW_NOTES: The new notes the sales rep just typed.

INSTRUCTIONS:
- Parse the NEW_NOTES generously (expand abbreviations, infer context).
- MERGE the new info into the EXISTING_PROFILE.
- If new info conflicts with old info, the NEW_NOTES take precedence.
- If the NEW_NOTES mention a new topic (e.g., "wife's name"), add it to the structure dynamically.
- Do NOT delete existing fields unless explicitly contradicted by new notes.

RETURN STRUCTURE (JSON ONLY):
{
  "timestamp": "ISO 8601 string",
  "embedding_summary": "One paragraph summary of the WHOLE relationship so far",
  "contact": {
    "name": "string",
    "title": "string",
    "company": "string",
    "email": "string",
    "phone": "string",
    "location": "string",
    "role_in_buying_process": "string",
    "confidence_flags": {"field": "High/Medium/Low"}
  },
  "insights": [
    {
      "type": "pain_point|requirement|timeline|budget|competitor|stakeholder|personal_context|rep_note",
      "content": "string",
      "implication": "string",
      "confidence": "High/Medium/Low",
      "retrieval_tags": ["tag1"]
    }
  ],
  "calculated_intelligence": {
    "lead_score": {"value": 0-100, "reasoning": "string"},
    "buying_stage": {"value": "string", "reasoning": "string"},
    "urgency": {"value": "High/Medium/Low", "reasoning": "string"}
  },
  "relationships": {
    "nodes": [{"id": "string", "type": "person|company", "name": "string"}],
    "edges": [{"source": "string", "target": "string", "type": "string"}]
  },
  "retrieval_tags": ["tag1", "tag2"]
}
"""

def generate_embedding(text: str) -> list[float]:
    """Generate embedding using Gemini."""
    result = genai.embed_content(
        model=embedding_model,
        content=text
    )
    return result['embedding']

def parse_notes(notes: str, existing_data: dict = None) -> dict:
    """Send notes + existing profile to Gemini for merging."""
    timestamp = datetime.utcnow().isoformat() + "Z"
    
    # Convert existing data to string, or empty JSON object if None
    existing_json_str = json.dumps(existing_data) if existing_data else "{}"

    # Format the NEW prompt with both inputs
    # Note: We append the specific inputs to the bottom of the prompt we defined in Step 2
    full_prompt = PARSING_PROMPT + f"""
    
    ---
    EXISTING_PROFILE: {existing_json_str}
    ---
    NEW_NOTES: {notes}
    TIMESTAMP: {timestamp}
    """
    
    response = gemini_model.generate_content(full_prompt)
    
    # Clean up the response (remove ```json markdown tags)
    text = response.text.strip()
    if text.startswith("```json"):
        text = text[7:]
    if text.startswith("```"):
        text = text[3:]
    if text.endswith("```"):
        text = text[:-3]
    
    return json.loads(text.strip())

def find_existing_prospect(parsed: dict, user_id: str):
    """Check if prospect already exists."""
    contacts = parsed.get("contacts", [])
    if not contacts:
        return None
    
    contact = contacts[0]
    name = contact.get("name")
    email = contact.get("email")
    company = contact.get("company")
    
    # Try email match first (most reliable)
    if email:
        result = supabase.table("prospects").select("*").eq("user_id", user_id).ilike("email", email).execute()
        if result.data:
            return result.data[0]
    
    # Try name + company match
    if name and company:
        result = supabase.table("prospects").select("*").eq("user_id", user_id).ilike("normalized_name", name.lower().strip()).ilike("normalized_company", company.lower().strip()).execute()
        if result.data:
            return result.data[0]
    
    # Try name only match
    if name:
        result = supabase.table("prospects").select("*").eq("user_id", user_id).ilike("normalized_name", name.lower().strip()).execute()
        if result.data:
            return result.data[0]
    
    return None

# --- 2. UPDATED API ENDPOINT (The Read-Update-Write Loop) ---
@app.post("/parse")
async def parse_call_notes(input: CallInput):
    """Adaptive endpoint: Merges new notes into the existing prospect profile."""
    try:
        # A. LOOKUP: Do we already know this person?
        # We use a placeholder empty dict if they are new.
        existing_record = None
        
        # We perform a "dry run" parse first to get the name/email to search for
        # (In a production app, you might search by vector or explicit ID, 
        # but for now we'll do a quick check).
        # actually, let's try to find them based on the raw notes first? 
        # No, that's inefficient. 
        # STRATEGY: We will parse the notes, get the email/name, THEN check DB.
        # If DB exists, we RE-PARSE with the context.
        
        # 1. Initial Parse (Cold)
        parsed = parse_notes(input.notes, existing_data=None)
        
        # 2. Check DB for match
        existing_record = find_existing_prospect(parsed, input.user_id)
        
        # 3. If found, RE-PARSE with context (Warm)
        # This ensures the AI merges the old facts with the new facts
        if existing_record:
            # Grab the 'backpack' data from the DB
            current_profile = existing_record.get("profile_data", {})
            # Ask Gemini to merge them
            parsed = parse_notes(input.notes, existing_data=current_profile)

        # 4. Generate Embedding for the summary
        embedding = generate_embedding(parsed.get("embedding_summary", input.notes))
        
        # 5. Prepare the Payload
        # We map the "Core" fields to columns for easy SQL sorting
        # But we dump the WHOLE structure into "profile_data"
        contact = parsed.get("contact", {})
        
        payload = {
            "user_id": input.user_id,
            "updated_at": datetime.utcnow().isoformat(),
            "contact_name": contact.get("name"),
            "company_name": contact.get("company"),
            "email": contact.get("email"),
            "phone": contact.get("phone"),
            "title": contact.get("title"),
            "profile_data": parsed,  # <--- THIS IS THE KEY CHANGE
            "embedding": embedding,
            "embedding_summary": parsed.get("embedding_summary")
        }

        # 6. Save to Supabase (Upsert)
        if existing_record:
            # Update
            supabase.table("prospects").update(payload).eq("id", existing_record["id"]).execute()
            prospect_id = existing_record["id"]
            action = "updated"
        else:
            # Insert
            res = supabase.table("prospects").insert(payload).execute()
            prospect_id = res.data[0]["id"]
            action = "created"

        return {
            "status": "success",
            "action": action,
            "prospect_id": prospect_id,
            "data": parsed
        }

    except json.JSONDecodeError as e:
        raise HTTPException(status_code=422, detail=f"AI returned invalid JSON: {str(e)}")
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@app.get("/health")
async def health():
    return {"status": "healthy"}

@app.get("/prospects")
async def get_prospects(user_id: str = None):
    """Fetch all prospects. Optional: filter by user_id."""
    query = supabase.table("prospects").select("*")
    
    # If a specific user_id is passed, filter by it. 
    # Otherwise, return all (useful for admin/debugging).
    if user_id:
        query = query.eq("user_id", user_id)
        
    result = query.execute()
    return result.data

    # --- ADD THIS TO THE BOTTOM OF main.py ---

class SearchInput(BaseModel):
    query: str
    user_id: str
    limit: int = 5

@app.post("/search")
async def search_prospects(input: SearchInput):
    """Production Semantic Search: Offloads math to Postgres/pgvector."""
    try:
        # 1. Embed the user's query (Convert text to numbers)
        query_vector = generate_embedding(input.query)
        
        # 2. Call the RPC (Remote Procedure Call) on Supabase
        # We are telling the database: "Run the 'match_prospects' function"
        response = supabase.rpc(
            "match_prospects",
            {
                "query_embedding": query_vector,
                "match_threshold": 0.50,       # Lower threshold catches more "fuzzy" matches
                "match_count": input.limit,    # Retrieve only top X results
                "filter_user_id": input.user_id # Strict security filter
            }
        ).execute()
        
        # 3. Format the results for the frontend
        formatted_results = []
        for match in response.data:
            formatted_results.append({
                "score": match['similarity'], # 0.0 to 1.0 score calculated by DB
                "id": match['id'],
                "name": match['contact_name'],
                "company": match['company_name'],
                # Robustly handle missing summaries
                "summary": match.get('profile_data', {}).get('embedding_summary', 'No summary available'),
                "full_profile": match['profile_data']
            })
            
        return formatted_results

    except Exception as e:
        print(f"Search Error: {str(e)}") # Print to terminal for debugging
        raise HTTPException(status_code=500, detail=f"Search failed: {str(e)}")