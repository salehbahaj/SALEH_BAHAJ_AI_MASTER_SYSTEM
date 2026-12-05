# SALEH BAHAJ AI MASTER SYSTEM

Your Personal Multimodal Artificial Intelligence Platform  
Developed by Saleh Bahaj

A local-first Arabic and English Flask application for Gemini chat and image understanding, YOLO object detection, Whisper transcription, gTTS speech, document analysis, and AI writing tools.

## Start on Windows

1. Install Python 3.10 or newer and enable **Add Python to PATH** in its installer.
2. Copy `.env.example` to `.env` if the launcher has not created it.
3. Add your Gemini key to `GEMINI_API_KEY` in `.env` to enable chat, image analysis, document AI, and AI tools.
4. Double-click `run.bat`.

PowerShell alternative:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
Copy-Item .env.example .env
python -m app
```

Open <http://127.0.0.1:5000>. The default bind address is `127.0.0.1`; set `HOST` explicitly only if you intend to expose the app to another device. The app runs with Flask debug and the reloader disabled by default.

## Configure AI services

### Gemini

Create a Gemini API key in Google AI Studio and put it in `.env`:

```dotenv
GEMINI_API_KEY=your_key_here
GEMINI_MODEL=gemini-3.5-flash-lite
GEMINI_FALLBACK_MODEL=gemini-3.8-flash
GEMINI_TIMEOUT_SECONDS=45
GEMINI_MAX_RETRIES=1
```

The key is read by Flask and sent in the `x-goog-api-key` request header. It is never placed in browser storage or returned by the settings API. Change `GEMINI_MODEL` when you want a different supported model. Transient Gemini errors such as HTTP 503 are retried once with a short backoff; if the primary model returns 503 or times out, the app tries `GEMINI_FALLBACK_MODEL`. A fallback call may incur usage charges depending on your API project tier, so check Google's current pricing. The timeout and retry count can be adjusted with the settings above. If a key is absent, Gemini-backed features return a clear setup message instead of a generated placeholder.

Provider diagnostics are written to `instance/saleh-ai.log`. They include HTTP status and sanitized transport errors, never the Gemini API key or document contents.

References: [Gemini API models](https://ai.google.dev/gemini-api/docs/models), [Gemini generateContent REST API](https://ai.google.dev/gemini-api/docs/generate-content), [Ultralytics YOLO11](https://docs.ultralytics.com/models/yolo11/).

### Speech recognition

Install the optional Whisper package:

```powershell
python -m pip install -r requirements-speech.txt
```

The speech requirements also install [imageio-ffmpeg](https://github.com/imageio/imageio-ffmpeg), which supplies a bundled FFmpeg executable if no system binary is found. A system FFmpeg from the [official FFmpeg download page](https://ffmpeg.org/download.html) can instead be selected through PATH or `FFMPEG_PATH`. `WHISPER_MODEL` selects the model and `WHISPER_MODEL_DIR` selects its local cache (default `models/whisper`). `tiny` is configured for this installation to reduce CPU and memory needs; its checkpoint is downloaded once and retained locally. CPU inference is used when CUDA is unavailable. Microphone capture is handled by `MediaRecorder`; audio is converted by FFmpeg to mono 16 kHz WAV, passed to Whisper with Arabic transcription enabled, then removed from the temporary directory.

If FFmpeg is installed outside PATH, set `FFMPEG_PATH=C:/ffmpeg/bin/ffmpeg.exe` in `.env`.

### Object detection

Install the optional OpenCV and Ultralytics packages:

```powershell
python -m pip install -r requirements-vision.txt
```

Place a trusted YOLO11 detection model at `models/yolo11n.pt`, or set `YOLO_MODEL_PATH` in `.env` to its path. The app does not silently download model weights. Detection results include labels, confidence, counts, boxes, and a downloadable annotated image. The model supports the classes it was trained on; it does not recognize every possible object.

### Text to speech

gTTS is included in the core requirements. It sends text to Google's text-to-speech service, so it needs an internet connection. The generated MP3 is attached to the saved operation and remains available until that history item is deleted.

## Features and data

- **Chat:** Gemini REST integration with stored conversation context, new/delete conversation, and code-safe Markdown rendering.
- **Image analysis:** validated image upload sent to a vision-capable Gemini model. The source image, request, and result are saved in the operation history.
- **Object detection:** OpenCV image decoding and Ultralytics YOLO inference with bounding boxes and confidence values. Both the source and annotated image are attached to the history entry.
- **Speech:** browser microphone recording or audio upload; FFmpeg normalization and Whisper transcription; gTTS MP3 output. Uploaded audio and generated MP3 files are linked to their saved operation.
- **Documents:** PDF, DOCX, and TXT text extraction; Gemini summary, key points, definitions, grounded Q&A, and translation. Extracted text stays in SQLite and the original upload is retained with its history operation until the user deletes it. Scanned PDFs without an embedded text layer need OCR, which is not included.
- **Tool history:** all tools use the existing `conversations` and `messages` tables. Each operation has a tool type, timestamps, request/result messages, and any associated files. Files are stored under `instance/attachments`; the history screen filters by tool and opens full details.
- **AI tools:** real Gemini calls for summaries, rewriting, translation, keywords, code explanation/review, and quiz generation.
- **History and settings:** SQLite conversation, message, document, setting, and activity tables; Arabic/English UI; dark/light themes.

The app binds to localhost and uses generated per-run Flask signing material unless `FLASK_SECRET_KEY` is supplied. Avoid exposing it to a network without configuring authentication and deployment security. Do not put API keys into JavaScript, chat prompts, or version control.

## Lecture source review

All files under `references/lectures` were reviewed: `NSR_AI_CHAT.txt`, `_NSR_AI_CHAT.pdf`, `NSR_AI_SPEECH_SYSTEM.pdf`, and `OpenCV_YOLO11-1-1_261116_093709.pdf`. No lecture DOCX, Python, or IPYNB files were present.

| Source-backed in the lectures | Extended from the lectures | Added for this platform |
|---|---|---|
| Flask and JavaScript client; Gemini REST `generateContent`; context history; Whisper; FFmpeg mono/16 kHz preparation; gTTS; OpenCV; NumPy; Ultralytics YOLO11; model labels, confidence, counts, annotated image | Move the Colab examples to a local Windows Flask app; load Whisper/YOLO lazily; secure API key on the server; validate uploads; use temporary audio files; keep model paths configurable | SQLite persistence, document extraction and grounded Q&A, bilingual dashboard, themes, activity history, AI writing tools, status checks, modular blueprints |

The lecture chat and speech sample code is presented for Colab and includes environment-specific paths. Its intended providers and processing steps are preserved, while the application structure, validation, storage, and local startup are rebuilt for Windows.

## Project layout

```text
app.py, config.py
app/routes/       Flask blueprints for pages, chat, media, documents, tools, settings
app/services/     Gemini, document, speech, and vision adapters
app/models/       SQLite data access
templates/        Shared dashboard and tool pages
static/           Responsive RTL/LTR interface and JavaScript interactions
tests/            Flask API and persistence tests
instance/         Local SQLite database and transient uploads
```

## Tests

Run the standard-library test suite:

```powershell
python -m unittest discover -v
```

The tests cover startup and page rendering, status, conversation persistence, API-key absence, upload validation, document extraction, and speech input errors. They do not call external Gemini/TTS APIs, install Whisper/YOLO, download model weights, or claim model inference works without those optional local requirements.
