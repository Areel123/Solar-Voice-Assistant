from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import RedirectResponse
from fastapi.staticfiles import StaticFiles
from backend.app.db.session import engine, Base
from backend.app.services.stt_service import STTService
from backend.app.services.llm_service import LLMService
from backend.app.services.tts_service import TTSService
import asyncio
import json
import base64
import os

app = FastAPI(title="Solar Voice Agent API")

# Mount frontend
app.mount("/static", StaticFiles(directory="frontend"), name="static")

# Initialize services
stt_service = STTService()
llm_service = LLMService()
tts_service = TTSService()

@app.on_event("startup")
async def startup():
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

@app.get("/")
async def root():
    return RedirectResponse(url="/static/index.html")


async def send_tts(websocket: WebSocket, text: str):
    """
    Generates TTS audio via ElevenLabs and sends it.
    If ElevenLabs fails (quota / error), falls back to browser TTS via tts_text message.
    """
    audio_out = await asyncio.to_thread(tts_service.generate_audio, text)
    if audio_out:
        audio_b64 = base64.b64encode(audio_out).decode('utf-8')
        await websocket.send_json({"type": "audio", "data": audio_b64})
    else:
        # Fallback: tell the browser to speak the text itself
        print("TTS fallback: using browser Web Speech API")
        await websocket.send_json({"type": "tts_text", "data": text})


@app.websocket("/ws/call")
async def websocket_endpoint(websocket: WebSocket):
    await websocket.accept()
    print("Client connected to voice stream")

    chat_history = []
    current_task = None

    async def send_greeting():
        try:
            greeting = (
                "Hello! I am your SunRise Energy expert. "
                "How can I help you with your solar needs today?"
            )
            await websocket.send_json({"type": "transcript", "role": "agent", "text": greeting})
            await send_tts(websocket, greeting)
        except asyncio.CancelledError:
            pass

    async def process_turn(text: str):
        try:
            # Show user transcript immediately
            await websocket.send_json({"type": "transcript", "role": "user", "text": text})

            # Generate LLM response
            print("Agent thinking...")
            agent_text = await asyncio.to_thread(
                llm_service.get_response, text, chat_history
            )
            print(f"Agent Response: {agent_text}")

            # Update history
            chat_history.append({"role": "user", "content": text})
            chat_history.append({"role": "assistant", "content": agent_text})

            # Send agent transcript
            await websocket.send_json({"type": "transcript", "role": "agent", "text": agent_text})

            # Send TTS (ElevenLabs with browser fallback)
            await send_tts(websocket, agent_text)
        except asyncio.CancelledError:
            print("Response generation cancelled due to barge-in.")

    # Start greeting as a cancelable task
    current_task = asyncio.create_task(send_greeting())

    try:
        while True:
            message = await websocket.receive()
            user_text = ""

            # 1. Handle Binary Audio
            if "bytes" in message:
                audio_bytes = message["bytes"]
                if len(audio_bytes) < 1000:
                    continue
                user_text = await asyncio.to_thread(stt_service.transcribe, audio_bytes)
                if user_text:
                    print(f"User (Voice): {user_text}")

            # 2. Handle Text Input
            elif "text" in message:
                try:
                    data = json.loads(message["text"])
                    if data.get("type") == "text":
                        user_text = data.get("data", "")
                        print(f"User (Typed): {user_text}")
                    elif data.get("type") == "barge_in":
                        if current_task and not current_task.done():
                            print("Barge-in detected: cancelling current generation.")
                            current_task.cancel()
                        continue
                except:
                    pass

            # 3. Process if valid input
            if user_text and len(user_text.strip()) >= 2:
                # User spoke or typed something valid.
                # Stop any agent audio that's playing currently on the frontend
                await websocket.send_json({"type": "stop_audio"})

                # If the agent is currently thinking or generating TTS, cancel it!
                if current_task and not current_task.done():
                    current_task.cancel()

                # Start the new response generation as a new task
                current_task = asyncio.create_task(process_turn(user_text))

    except WebSocketDisconnect:
        print("Client disconnected")
    except RuntimeError as e:
        if "disconnect message has been received" in str(e):
            print("Client disconnected")
        else:
            print(f"WebSocket Loop Error: {e}")
    except Exception as e:
        print(f"WebSocket Loop Error: {e}")
    finally:
        try:
            await websocket.close()
        except:
            pass


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8000)