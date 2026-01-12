import os
from dotenv import load_dotenv
from supabase import create_client
import google.generativeai as genai

load_dotenv()

# Supabase client
supabase = create_client(
    os.getenv("SUPABASE_URL"),
    os.getenv("SUPABASE_KEY")
)

# Gemini configuration
genai.configure(api_key=os.getenv("GEMINI_API_KEY"))
gemini_model = genai.GenerativeModel("gemini-2.0-flash")
embedding_model = "models/text-embedding-004"