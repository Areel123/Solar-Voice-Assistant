import os
from groq import Groq
from dotenv import load_dotenv
from backend.app.services.pinecone_service import PineconeService

load_dotenv()

class LLMService:
    def __init__(self):
        self.client = Groq(api_key=os.getenv("GROQ_API_KEY"))
        self.pinecone = PineconeService()
        self.system_prompt = """
You are a professional solar energy sales agent for SunRise Energy Solutions.
Use the provided context to answer questions accurately.
Keep all responses SHORT and natural for voice conversation — no bullet points, no markdown, no asterisks, no special characters.

ORDER RULES (follow exactly):
1. To place an order, collect: customer name, product/package name, quantity, and delivery address.
2. Once you have ALL four details confirmed by the user, you MUST output EXACTLY this format on its own line:
ORDER_CONFIRMED {"customer_name": "<name>", "product": "<product>", "quantity": <number>, "address": "<address>"}
3. Do NOT say the order is confirmed or processed without outputting ORDER_CONFIRMED with the JSON.
4. After ORDER_CONFIRMED line, add a short friendly closing sentence only.
5. If you don't know something, say you will check with a specialist.
"""

    def get_response(self, user_query, chat_history=[]):
        # 1. Skip Pinecone RAG for simple greetings or extremely short conversational inputs
        conversational_triggers = {"hello", "hi", "hey", "bye", "thanks", "thank you", "yes", "no", "ok", "okay", "hello?", "hi there"}
        query_clean = user_query.strip().lower().replace("?", "").replace("!", "")
        
        if len(query_clean.split()) < 3 or query_clean in conversational_triggers:
            context = "User is just exchanging greetings or giving a simple short response. No specific solar system catalog context needed."
        else:
            context = self.pinecone.query(user_query)
        
        # 2. Prepare messages
        messages = [
            {"role": "system", "content": f"{self.system_prompt}\n\nContext:\n{context}"}
        ]
        messages.extend(chat_history)
        messages.append({"role": "user", "content": user_query})
        
        # 3. Get completion from Groq
        completion = self.client.chat.completions.create(
            model="llama-3.1-8b-instant",  # smaller model, separate token pool
            messages=messages,
            temperature=0.7,
            max_tokens=300
        )
        
        return completion.choices[0].message.content
