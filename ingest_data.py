import os
import sys

# Add the current directory to sys.path so it can find backend/
sys.path.append(os.path.abspath(os.getcwd()))

from backend.app.services.pinecone_service import PineconeService

def ingest_data():
    print("--- Starting Data Ingestion ---")
    try:
        print("Initializing Pinecone Service...")
        service = PineconeService()
        print("Service initialized successfully.")
        
        data_dir = "data"
        if not os.path.exists(data_dir):
            print(f"Error: {data_dir} directory not found.")
            return

        pdf_files = [f for f in os.listdir(data_dir) if f.endswith('.pdf')]
        
        if not pdf_files:
            print("No PDF files found in data/ directory.")
            return

        for pdf_file in pdf_files:
            file_path = os.path.join(data_dir, pdf_file)
            chunks = service.process_pdf(file_path)
            if chunks:
                service.upsert_to_pinecone(chunks)
            else:
                print(f"No text extracted from {pdf_file}")
                
    except Exception as e:
        print(f"An error occurred: {e}")

if __name__ == "__main__":
    ingest_data()
