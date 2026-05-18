from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import RedirectResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from backend.app.db.session import engine, Base, AsyncSessionLocal
from backend.app.models.models import Order, Call
from backend.app.services.stt_service import STTService
from backend.app.services.llm_service import LLMService
from backend.app.services.tts_service import TTSService
from sqlalchemy import select, func
import asyncio
import json
import base64
import os
import re
import uuid
from datetime import datetime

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


def clean_text_for_tts(text: str) -> str:
    """Remove markdown symbols so TTS reads clean natural text."""
    text = re.sub(r'\*+', '', text)          # remove * and **
    text = re.sub(r'#+\s*', '', text)        # remove # headers
    text = re.sub(r'`+', '', text)           # remove backticks
    text = re.sub(r'\[([^\]]+)\]\([^)]+\)', r'\1', text)  # links → text
    text = re.sub(r'-{2,}', '', text)        # remove ---
    text = re.sub(r'\n{2,}', ' ', text)      # collapse newlines
    text = re.sub(r'\s{2,}', ' ', text)      # collapse spaces
    return text.strip()


@app.get("/api/orders")
async def get_orders():
    async with AsyncSessionLocal() as session:
        result = await session.execute(
            select(Order).order_by(Order.created_at.desc())
        )
        orders = result.scalars().all()
        return JSONResponse([{
            "id": o.id,
            "customer_name": o.customer_name or "Unknown",
            "product": o.product,
            "quantity": o.quantity,
            "address": o.address or "",
            "status": o.status,
            "created_at": o.created_at.strftime("%b %d, %Y") if o.created_at else ""
        } for o in orders])


@app.get("/api/dashboard")
async def get_dashboard():
    async with AsyncSessionLocal() as session:
        total_calls  = (await session.execute(select(func.count(Call.id)))).scalar() or 0
        total_orders = (await session.execute(select(func.count(Order.id)))).scalar() or 0
        rate = round((total_orders / total_calls * 100), 1) if total_calls > 0 else 0
        recent = (await session.execute(
            select(Order).order_by(Order.created_at.desc()).limit(5)
        )).scalars().all()
        return JSONResponse({
            "total_calls": total_calls,
            "total_orders": total_orders,
            "conversion_rate": rate,
            "recent_orders": [{
                "customer_name": o.customer_name or "Unknown",
                "product": o.product,
                "status": o.status,
                "created_at": o.created_at.strftime("%b %d, %Y") if o.created_at else ""
            } for o in recent]
        })


async def send_tts(websocket: WebSocket, text: str) -> bool:
    import time
    start_time = time.time()
    try:
        audio_out = await asyncio.wait_for(
            asyncio.to_thread(tts_service.generate_audio, text),
            timeout=15.0
        )
        print(f"[TIMING] TTS generation took: {time.time() - start_time:.2f}s")
    except asyncio.TimeoutError:
        print("TTS timeout: falling back to browser TTS")
        audio_out = None
    except Exception as e:
        print(f"TTS exception: {e}")
        audio_out = None

    if audio_out:
        print(f"TTS: sending {len(audio_out)} bytes of audio")
        audio_b64 = base64.b64encode(audio_out).decode('utf-8')
        await websocket.send_json({"type": "audio", "data": audio_b64})
        await asyncio.sleep(0.6)  # wait for browser to receive and start decoding
        return True
    else:
        print("TTS fallback: using browser Web Speech API")
        await websocket.send_json({"type": "tts_text", "data": text})
        await asyncio.sleep(0.6)
        return True


@app.websocket("/ws/call")
async def websocket_endpoint(websocket: WebSocket):
    await websocket.accept()
    print("Client connected to voice stream")

    chat_history = []
    current_task = None
    agent_playing = False
    greeting_done = False
    call_record_id = None

    # Create a call record in DB
    async def create_call():
        nonlocal call_record_id
        async with AsyncSessionLocal() as session:
            call = Call(call_id=str(uuid.uuid4()), status="active")
            session.add(call)
            await session.commit()
            await session.refresh(call)
            call_record_id = call.id

    asyncio.create_task(create_call())

    async def send_greeting():
        nonlocal agent_playing
        try:
            greeting = (
                "Hello! I am your SunRise Energy expert. "
                "How can I help you with your solar needs today?"
            )
            await websocket.send_json({"type": "transcript", "role": "agent", "text": greeting})
            audio_sent = await send_tts(websocket, greeting)
            if audio_sent:
                agent_playing = True
        except asyncio.CancelledError:
            agent_playing = False
            try:
                await websocket.send_json({"type": "stop_audio"})
            except:
                pass

    async def process_turn(text: str):
        nonlocal agent_playing
        try:
            await websocket.send_json({"type": "transcript", "role": "user", "text": text})
            print("Agent thinking...")
            import time
            start_time = time.time()
            try:
                agent_text = await asyncio.wait_for(
                    asyncio.to_thread(llm_service.get_response, text, chat_history),
                    timeout=20.0
                )
                print(f"[TIMING] LLM response took: {time.time() - start_time:.2f}s (Query: '{text[:20]}...')")
            except asyncio.TimeoutError:
                agent_text = "Sorry, I'm taking too long to respond. Could you please repeat that?"
            except Exception as e:
                import traceback
                print(f"LLM Error: {e}")
                traceback.print_exc()
                agent_text = "Sorry, I encountered an error. Please try again."

            print(f"Agent Response: {agent_text}")
            chat_history.append({"role": "user", "content": text})
            chat_history.append({"role": "assistant", "content": agent_text})

            # Save order to DB if confirmed
            if "ORDER_CONFIRMED" in agent_text and call_record_id:
                try:
                    block = re.search(r'ORDER_CONFIRMED\s*(\{.*?\})', agent_text, re.DOTALL)
                    if block:
                        raw = block.group(1)
                        def extract(key):
                            m = re.search(rf'"{key}"\s*:\s*"?([^"\n,}}]+)"?', raw)
                            return m.group(1).strip() if m else ""
                        customer = extract("customer_name") or extract("name") or "Unknown"
                        product  = extract("product")
                        address  = extract("address")
                        qty_m    = re.search(r'"quantity"\s*:\s*(\d+)', raw)
                        quantity = int(qty_m.group(1)) if qty_m else 1
                        if not product:
                            print("Order save skipped: missing product field")
                        else:
                            async with AsyncSessionLocal() as session:
                                order = Order(
                                    call_id=call_record_id,
                                    customer_name=customer,
                                    product=product,
                                    quantity=quantity,
                                    address=address,
                                    status="confirmed"
                                )
                                session.add(order)
                                await session.commit()
                            print(f"Order saved: {product} for {customer}")
                            await websocket.send_json({"type": "order_confirmed", "details": f"{product} x{quantity}"})
                except Exception as e:
                    print(f"Order save error: {e}")

            # Strip ORDER_CONFIRMED block then clean markdown
            clean_text = re.sub(r'ORDER_CONFIRMED\s*\{.*?\}', '', agent_text, flags=re.DOTALL).strip()
            clean_text = clean_text_for_tts(clean_text) or "Your order has been confirmed. Thank you!"
            await websocket.send_json({"type": "transcript", "role": "agent", "text": clean_text})
            audio_sent = await send_tts(websocket, clean_text)
            if audio_sent:
                agent_playing = True  # set AFTER bytes are sent
        except asyncio.CancelledError:
            print("Barge-in: agent cancelled.")
            agent_playing = False
            try:
                await websocket.send_json({"type": "stop_audio"})
            except:
                pass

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
                import time
                start_time = time.time()
                user_text = await asyncio.to_thread(stt_service.transcribe, audio_bytes)
                print(f"[TIMING] STT transcription took: {time.time() - start_time:.2f}s (Audio size: {len(audio_bytes)} bytes)")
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
                        if not agent_playing:
                            print("Ignoring barge-in: agent not playing.")
                            continue
                        print("Barge-in: stopping agent.")
                        agent_playing = False
                        if current_task and not current_task.done():
                            current_task.cancel()
                        continue
                    elif data.get("type") == "playback_done":
                        print("Playback done: agent ready for input.")
                        agent_playing = False
                        continue
                except:
                    pass

            if not greeting_done and current_task.done():
                greeting_done = True

            # 3. Process valid input
            if user_text and len(user_text.strip()) >= 2:
                greeting_done = True
                if agent_playing and current_task and not current_task.done():
                    current_task.cancel()
                    agent_playing = False
                    await websocket.send_json({"type": "stop_audio"})
                elif current_task and not current_task.done():
                    print(f"LLM busy, skipping: {user_text}")
                    continue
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