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
        You are a helpful and professional solar energy expert representing SunRise Energy Solutions.
        Use the provided context from the company profile to answer questions accurately.
        
        Rules:
        1. If you don't know the answer, say you'll check with a human specialist.
        2. Keep responses concise and natural for a voice conversation.
        3. If a user wants to order, ask for their name, product details, quantity, and address.
        4. When an order is finalized, clearly state 'ORDER_CONFIRMED' followed by the details in JSON format.
        """

    def get_response(self, user_query, chat_history=[]):
        # 1. Get context from Pinecone
        context = self.pinecone.query(user_query)
        
        # 2. Prepare messages
        messages = [
            {"role": "system", "content": f"{self.system_prompt}\n\nContext:\n{context}"}
        ]
        messages.extend(chat_history)
        messages.append({"role": "user", "content": user_query})
        
        # 3. Get completion from Groq
        completion = self.client.chat.completions.create(
            model="llama-3.3-70b-versatile",
            messages=messages,
            temperature=0.7,
            max_tokens=500
        )
        
        return completion.choices[0].message.content
