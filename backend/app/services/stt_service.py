import os
import httpx
from dotenv import load_dotenv, find_dotenv

try:
    load_dotenv(find_dotenv(), override=True)
except:
    pass

class STTService:
    def __init__(self):
        self.api_key = os.getenv("DEEPGRAM_API_KEY")
        if not self.api_key:
            try:
                env_path = find_dotenv() or ".env"
                if os.path.exists(env_path):
                    with open(env_path, "r") as f:
                        for line in f:
                            if "DEEPGRAM_API_KEY" in line and "=" in line:
                                self.api_key = line.split("=")[1].strip().strip('"').strip("'")
                                break
            except:
                pass

        if not self.api_key:
            print("CRITICAL: DEEPGRAM_API_KEY missing!")
        else:
            print(f"STT Ready (Deepgram Key: {self.api_key[:4]}...)")

    def transcribe(self, audio_bytes):
        """
        Transcribes audio bytes using Deepgram nova-2.
        Returns transcript string or empty string if nothing detected.
        """
        if not self.api_key:
            return ""

        try:
            url = "https://api.deepgram.com/v1/listen?model=nova-2&smart_format=true&language=en"
            headers = {
                "Authorization": f"Token {self.api_key}",
                "Content-Type": "audio/webm"
            }

            with httpx.Client() as client:
                response = client.post(url, headers=headers, content=audio_bytes, timeout=10.0)

            if response.status_code != 200:
                print(f"Deepgram API Error: {response.status_code} - {response.text}")
                return ""

            data = response.json()
            alternatives = (
                data.get("results", {})
                    .get("channels", [{}])[0]
                    .get("alternatives", [{}])
            )
            transcript = alternatives[0].get("transcript", "").strip()

            if not transcript:
                print("Deepgram: Silence detected (No words found)")
                return ""

            return transcript

        except Exception as e:
            print(f"Deepgram STT Error: {e}")
            return ""