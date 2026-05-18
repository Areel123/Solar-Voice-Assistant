# ☀️ SunRise Energy Solutions — AI Solar Voice Agent

[![Python Version](https://img.shields.io/badge/python-3.10%20%7C%203.11-blue?logo=python&logoColor=white)](https://www.python.org/)
[![FastAPI](https://img.shields.io/badge/FastAPI-005571?logo=fastapi)](https://fastapi.tiangolo.com/)
[![PostgreSQL](https://img.shields.io/badge/PostgreSQL-4169E1?logo=postgresql&logoColor=white)](https://www.postgresql.org/)
[![Pinecone](https://img.shields.io/badge/Pinecone-VectorDB-C10A3A)](https://www.pinecone.io/)
[![Deepgram](https://img.shields.io/badge/Deepgram-STT-00F1FF?logoColor=black)](https://deepgram.com/)
[![Groq](https://img.shields.io/badge/Groq-Llama%203.1-orange)](https://groq.com/)
[![ElevenLabs](https://img.shields.io/badge/ElevenLabs-TTS-yellow)](https://elevenlabs.io/)

A premium, production-ready, low-latency conversational AI voice agent built to help customers explore, configure, and place orders for solar panel installations. Utilizing an advanced combination of **FastAPI WebSockets**, **Speech-to-Text**, **Vector Search RAG**, **Fast LLM Inference**, and **Text-to-Speech**, this agent operates like a real-time human expert.

---

## 🏗️ System Architecture & Data Flow

The assistant uses an asynchronous, bidirectional pipeline that streams audio packets and text between the browser client and backend microservices:

```mermaid
graph TD
    A[Microphone / Web VAD] -->|Audio WebM Blobs| B(FastAPI WebSocket)
    B -->|Audio Bytes| C[Deepgram Nova-2 STT]
    C -->|User Transcript| B
    B -->|Transcript Text| D{Conversational Filter}
    
    D -->|Conversational / Short| E[Direct Groq Llama-3.1 LLM]
    D -->|Product Queries| F[SentenceTransformer Embeddings]
    F -->|Query Vector| G[(Pinecone RAG Vector DB)]
    G -->|Solar Catalog Context| E
    
    E -->|Agent Response Text| H{TTS Cache Look-up}
    H -->|Cache Hit| B
    H -->|Cache Miss| I[ElevenLabs TTS Convert]
    I -->|Synthesized MP3 Bytes| H
    B -->|Base64 Audio Data| J[Web Audio API Playback]
    
    E -->|ORDER_CONFIRMED JSON| K[(PostgreSQL Database)]
```

---

## ⚡ Low-Latency Optimizations

This voice assistant is fine-tuned for high-performance conversational speech, featuring three crucial speed optimizations to achieve **sub-second latency**:

1. **Tightened Client-Side VAD (Voice Activity Detection):**
   * Configured to automatically halt recording and upload voice data after only `600ms` of silence.
   * Restricts idle silence buffering to keep upload file sizes extremely tiny (< 50 KB instead of 600 KB+), enabling blazing-fast STT.
2. **Pinecone RAG Bypass on Greetings:**
   * Checks conversational triggers (e.g. *"Hello"*, *"Yes"*, *"Bye"*) and completely skips local sentence embedding and Pinecone vector queries for non-technical turns, speeding up LLM response to **~200ms**.
3. **In-Memory Text-to-Speech Caching:**
   * Caches ElevenLabs output bytes. Any static or recurring agent sentences (like the initial welcome greeting) bypass the TTS API completely, resolving in **0.0ms**.

---

## 🛠️ Project Structure

```text
├── backend
│   └── app
│       ├── db
│       │   └── session.py       # Async SQLAlchemy session configuration
│       ├── main.py             # FastAPI WebSocket core & route entry point
│       ├── models
│       │   └── models.py       # SQL Alchemy database schemas (Calls & Orders)
│       └── services
│           ├── llm_service.py  # Groq Llama-3.1 Reasoning & RAG routing
│           ├── pinecone_service.py # Vector embedding & document retrieval
│           ├── tts_service.py  # ElevenLabs Speech Synthesis with caching
│           └── stt_service.py  # Deepgram Audio Transcription
├── frontend
│   ├── css                     # Modern UI styling stylesheet
│   ├── js
│   │   └── main.js             # Client Web VAD & WebAudio playback engine
│   ├── index.html              # Main calling portal UI
│   ├── dashboard.html          # Conversion metrics & admin analytics
│   └── orders.html             # Customer orders tracker
├── data                        # Repository folder for solar catalog PDFs
├── ingest_data.py              # Knowledge ingestion CLI script
├── .env.example                # Shared environment variable template
└── requirements.txt            # Python dependencies
```

---

## 🚀 Quick Start Guide

### 1. Prerequisites
Ensure you have a running **PostgreSQL** database and Python **3.10+** installed.

### 2. Clone and Setup Environment
```bash
# Clone the repository and navigate in
git clone <repository_url>
cd Solar-Voice-Assistant

# Create and activate virtual environment
python3 -m venv venv
source venv/bin/activate

# Install dependencies
pip install -r requirements.txt
```

### 3. Configure API Credentials
Copy the environment variables template and configure your API keys:
```bash
cp .env.example .env
```
Fill out the variables inside `.env`:
* **PostgreSQL Connection Details:** Set `DATABASE_URL` (e.g. `postgresql+asyncpg://user:pass@localhost:5432/db`).
* **Deepgram API Key:** For instant audio transcription.
* **ElevenLabs API Key:** For high-quality text-to-speech audio.
* **Groq API Key:** For powering the Llama-3.1 agent reasoning.
* **Pinecone Index & Key:** For context-aware document search.

### 4. Seed the Solar Catalog (RAG Ingestion)
To feed product documents, user guides, or manuals (PDFs) to the agent:
1. Place your solar catalog PDFs into the `data/` folder.
2. Run the ingestion script to parse, embed, and upload the material to Pinecone:
```bash
python ingest_data.py
```

### 5. Start the Application
Fire up the FastAPI ASGI server:
```bash
uvicorn backend.app.main:app --host 0.0.0.0 --port 8000 --reload
```

Open your browser and navigate to:
👉 **`http://localhost:8000`**

*(Note: Chrome blocks microphone permissions on insecure contexts. Avoid using `0.0.0.0` or raw external IPs in the browser URL bar unless you configure `chrome://flags` secure exceptions. Always stick to `localhost` or `127.0.0.1` for local testing).*

---

## 📊 Live Timing Profiling

The application features active console metrics monitoring. Every voice interaction will print precise performance logs in your uvicorn server terminal, highlighting where time is spent:

```text
[TIMING] STT transcription took: 0.42s (Audio size: 28400 bytes)
[TIMING] LLM response took: 0.22s (Query: 'I want to order...')
[TIMING] TTS generation took: 1.15s
TTS: sending 63364 bytes of audio
```

---

## 🔒 License
This project is open-source and available under the [MIT License](LICENSE).
