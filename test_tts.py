import os
from dotenv import load_dotenv
from sarvamai import SarvamAI
from sarvamai.play import save


def main() -> None:
    load_dotenv()

    api_key = os.getenv("SARVAM_API_KEY")
    if not api_key:
        raise ValueError("SARVAM_API_KEY was not found in your .env file.")

    client = SarvamAI(api_subscription_key=api_key)

    response = client.text_to_speech.convert(
        text="ನಮಸ್ಕಾರ! ನಿಮಗೆ ಏನು ಬೇಕು?",
        model="bulbul:v3",
        speaker="shubh",
        language_code="kn-IN",
    )

    save(response, "output.wav")
    print("Saved audio to output.wav")


if __name__ == "__main__":
    main()
