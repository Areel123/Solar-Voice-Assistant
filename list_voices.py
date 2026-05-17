import os
from elevenlabs.client import ElevenLabs
from dotenv import load_dotenv

load_dotenv()

def list_voices():
    try:
        client = ElevenLabs(api_key=os.getenv("ELEVENLABS_API_KEY"))
        response = client.voices.get_all()
        
        print("\n--- Available Voices ---")
        for voice in response.voices:
            print(f"Name: {voice.name} | ID: {voice.voice_id} | Category: {voice.category}")
        print("------------------------\n")
        
    except Exception as e:
        print(f"Error: {e}")

if __name__ == "__main__":
    list_voices()
