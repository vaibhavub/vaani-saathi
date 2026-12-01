import os
from dotenv import load_dotenv
from sarvamai import SarvamAI
from sarvamai.play import save

# Load environment variables from the .env file in this folder
load_dotenv()

api_key = os.getenv("SARVAM_API_KEY")
if not api_key:
    raise ValueError("SARVAM_API_KEY was not found in your .env file.")

client = SarvamAI(api_subscription_key=api_key)

response = client.text_to_speech.convert(
    text="ನಮಸ್ಕಾರ! ನಿಮಗೆ ಏನು ಬೇಕು?",
    language_code="kn-IN",
    model="bulbul:v3",
    speaker="shubh",
)

save(response, "output.wav")
print("Saved audio to output.wav")
