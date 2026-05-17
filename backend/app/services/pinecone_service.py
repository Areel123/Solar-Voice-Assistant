import os
import uuid
from pinecone import Pinecone, ServerlessSpec
from sentence_transformers import SentenceTransformer
from pypdf import PdfReader
from dotenv import load_dotenv

load_dotenv()

class PineconeService:
    def __init__(self):
        self.index_name = os.getenv("PINECONE_INDEX_NAME")
        self.api_key = os.getenv("PINECONE_API_KEY")
        
        print(f"Connecting to Pinecone with index: {self.index_name}...")
        self.pc = Pinecone(api_key=self.api_key)
        
        print("Loading SentenceTransformer model...")
        self.model = SentenceTransformer('all-MiniLM-L6-v2')
        self.dimension = 384
        
        # Ensure index exists
        active_indexes = self.pc.list_indexes().names()
        if self.index_name not in active_indexes:
            print(f"Creating Pinecone index: {self.index_name}")
            self.pc.create_index(
                name=self.index_name,
                dimension=self.dimension,
                metric="cosine",
                spec=ServerlessSpec(
                    cloud="aws",
                    region="us-east-1"
                )
            )
        
        self.index = self.pc.Index(self.index_name)

    def process_pdf(self, file_path):
        """
        Extract text from PDF and return chunks.
        """
        print(f"Processing PDF: {file_path}")
        reader = PdfReader(file_path)
        text_chunks = []
        for page in reader.pages:
            text = page.extract_text()
            if text:
                # Basic chunking: split by paragraphs
                paragraphs = text.split('\n\n')
                for p in paragraphs:
                    if len(p.strip()) > 50:
                        text_chunks.append(p.strip())
        return text_chunks

    def upsert_to_pinecone(self, chunks):
        """
        Embed chunks and upsert to Pinecone.
        """
        print(f"Embedding and upserting {len(chunks)} chunks to Pinecone...")
        
        vectors = []
        for chunk in chunks:
            embedding = self.model.encode(chunk).tolist()
            vectors.append({
                "id": str(uuid.uuid4()),
                "values": embedding,
                "metadata": {"text": chunk}
            })
            
        # Upsert in batches of 100
        for i in range(0, len(vectors), 100):
            batch = vectors[i:i + 100]
            self.index.upsert(vectors=batch)
        
        print("Upsert complete successfully.")

    def query(self, query_text, top_k=3):
        """
        Query Pinecone for relevant solar product info.
        """
        query_embedding = self.model.encode(query_text).tolist()
        results = self.index.query(
            vector=query_embedding,
            top_k=top_k,
            include_metadata=True
        )
        
        context = ""
        for res in results['matches']:
            context += res['metadata']['text'] + "\n---\n"
        return context
