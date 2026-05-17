import os
from elevenlabs.client import ElevenLabs
from dotenv import load_dotenv

load_dotenv()

class TTSService:
    def __init__(self):
        api_key = os.getenv("ELEVENLABS_API_KEY")
        if not api_key:
            print("CRITICAL: ELEVENLABS_API_KEY missing!")
        else:
            print(f"TTS Ready (ElevenLabs Key: {api_key[:5]}...)")
        self.client = ElevenLabs(api_key=api_key)
        self.voice_id = "Xb7hH8MSUJpSbSDYk0k2"  # Alice (Female) - default voice on all accounts

    def generate_audio(self, text):
        """
        Generates audio using ElevenLabs free tier (eleven_flash_v2).
        Falls back to None on error so the frontend can use browser TTS.
        """
        try:
            audio_iterator = self.client.text_to_speech.convert(
                voice_id=self.voice_id,
                text=text,
                model_id="eleven_flash_v2",   # Free tier compatible
            )
            audio_bytes = b"".join(audio_iterator)
            if not audio_bytes:
                print("TTS Warning: ElevenLabs returned empty audio")
                return None
            return audio_bytes
        except Exception as e:
            print(f"ElevenLabs TTS Error: {e}")
            return None  # Frontend will fall back to browser TTS