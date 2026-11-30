# Voice Civic Issue Logger

Report a civic problem (streetlight, pothole, water leak, drainage, garbage) entirely by voice. The app extracts the details, reads them back, asks for confirmation, then files a ticket and reads out the ticket ID.

## Run

```bash
docker compose up --build
```

Open http://localhost:8000 in **Chrome, Edge or Safari** and allow the microphone. No `.env` file or API key is needed. Tickets persist in a Docker volume.

Optional: `cp .env.example .env` and set `ANTHROPIC_API_KEY` to add LLM-assisted extraction on top of the built-in rules. The header shows "key not set" or "key set" for this. If the key is missing or a call fails, the rules parser is used.

Without Docker: `pip install -r requirements.txt && python app.py`.

## Demo script

1. Tap the mic and say: *"Streetlight is out near Indiranagar 12th Main opposite the bus stop, dark for two nights."*
2. The app reads the summary back. Say *"Change location to Domlur flyover"*, then *"Confirm"*. The ticket ID is read aloud and appears in Live tickets.
3. Missing location: say *"There's a pothole on the road."* The app asks where. A vague answer like "near my house" is rejected and asked again.
4. Say *"Cancel"* at any step to discard the draft.

Other change commands: "change category to drainage", "change urgency to high", "make it urgent".

## How it works

- `static/index.html`: dialogue loop using SpeechRecognition (`en-IN`) and SpeechSynthesis. A text box appears only if speech recognition is unsupported or blocked.
- `app.py` (Flask + SQLite): `/api/interpret` extracts category, location, duration and urgency and detects confirm, cancel and corrections. `/api/tickets` creates and lists tickets (`CIV-00001`, timestamp, status "Submitted").
- Storage is a local SQLite file in the `/data` volume.

## Limits

- Chrome and Edge send audio to the browser vendor's speech service, so voice input needs internet. The page itself loads offline, and the text fallback appears if the speech service is unreachable.
- English (India) only. Hindi and Kannada are a natural next step.
- Rule-based extraction covers the five categories. Unrecognised issues are asked for by voice.
- No login or admin workflow yet. Status is always "Submitted".
