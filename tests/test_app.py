import io
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from requests.exceptions import ConnectionError as RequestsConnectionError

from PIL import Image

from app import create_app
from app.services.ai_provider import AIProviderError, _post_json, generate


class MasterSystemTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        root = Path(self.temp_dir.name)
        self.app = create_app({
            "TESTING": True,
            "DATABASE": str(root / "test.sqlite3"),
            "UPLOAD_DIR": str(root / "uploads"),
            "ATTACHMENTS_DIR": str(root / "attachments"),
            "GEMINI_API_KEY": "",
            "GEMINI_MODEL": "gemini-test",
            "YOLO_MODEL_PATH": str(root / "missing.pt"),
        })
        self.client = self.app.test_client()

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_home_and_tool_pages_render(self):
        for path in ("/", "/chat", "/image-analysis", "/detection", "/speech", "/documents", "/tools", "/history", "/settings"):
            response = self.client.get(path)
            self.assertEqual(response.status_code, 200, path)
            self.assertIn(b"SALEH BAHAJ", response.data)

    def test_status_reports_local_and_missing_optional_services(self):
        response = self.client.get("/api/status")
        self.assertEqual(response.status_code, 200)
        data = response.get_json()
        self.assertTrue(data["ok"])
        self.assertFalse(data["api_key_configured"])
        self.assertFalse(data["yolo_model_configured"])

    def test_chat_persists_user_and_model_messages(self):
        conversation = self.client.post("/api/conversations", json={})
        conversation_id = conversation.get_json()["id"]
        with patch("app.routes.chat.generate", return_value=("إجابة للاختبار.", "gemini-test")):
            sent = self.client.post(f"/api/chat/{conversation_id}", json={"message": "اشرح Flask"})
        self.assertEqual(sent.status_code, 200)
        self.assertEqual(sent.get_json()["model"], "gemini-test")
        detail = self.client.get(f"/api/conversations/{conversation_id}").get_json()
        self.assertEqual([item["role"] for item in detail["messages"]], ["user", "model"])
        self.assertEqual(detail["messages"][0]["content"], "اشرح Flask")

    def test_legacy_database_migrates_without_losing_chat_messages(self):
        root = Path(self.temp_dir.name)
        legacy_db = root / "legacy.sqlite3"
        db = sqlite3.connect(legacy_db)
        db.executescript("""
            CREATE TABLE conversations(id INTEGER PRIMARY KEY AUTOINCREMENT,title TEXT NOT NULL,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP);
            CREATE TABLE messages(id INTEGER PRIMARY KEY AUTOINCREMENT,conversation_id INTEGER NOT NULL
                REFERENCES conversations(id) ON DELETE CASCADE,role TEXT NOT NULL,content TEXT NOT NULL,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP);
            CREATE TABLE documents(id INTEGER PRIMARY KEY AUTOINCREMENT,filename TEXT NOT NULL,
                file_type TEXT NOT NULL,text_content TEXT NOT NULL,created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP);
            INSERT INTO conversations(title) VALUES ('قديم');
            INSERT INTO messages(conversation_id,role,content) VALUES (1,'user','رسالة محفوظة');
            INSERT INTO documents(filename,file_type,text_content) VALUES ('old.txt','txt','نص قديم محفوظ');
        """)
        db.commit()
        db.close()
        migrated = create_app({"TESTING": True, "DATABASE": str(legacy_db),
                               "UPLOAD_DIR": str(root / "legacy-uploads"),
                               "ATTACHMENTS_DIR": str(root / "legacy-attachments")})
        with migrated.test_client() as client:
            detail = client.get("/api/conversations/1").get_json()
            self.assertEqual(detail["kind"], "chat")
            self.assertEqual(detail["messages"][0]["content"], "رسالة محفوظة")
            self.assertEqual(client.get("/api/conversations").get_json()["conversations"][0]["id"], 1)
            legacy = client.get("/api/conversations/2").get_json()
            self.assertEqual(legacy["kind"], "document")
            self.assertTrue(legacy["metadata"]["legacy_import"])
            self.assertIn("نص قديم محفوظ", legacy["document"]["text_content"])
            self.assertEqual(client.delete("/api/conversations/2").status_code, 200)
        create_app({"TESTING": True, "DATABASE": str(legacy_db),
                    "UPLOAD_DIR": str(root / "legacy-uploads"),
                    "ATTACHMENTS_DIR": str(root / "legacy-attachments")})
        check = sqlite3.connect(legacy_db)
        self.assertEqual(check.execute("SELECT COUNT(*) FROM documents").fetchone()[0], 1)
        self.assertEqual(check.execute("SELECT COUNT(*) FROM conversations WHERE kind='document'").fetchone()[0], 0)
        check.close()

    def test_chat_missing_key_is_explained_and_not_saved(self):
        conversation_id = self.client.post("/api/conversations", json={}).get_json()["id"]
        response = self.client.post(f"/api/chat/{conversation_id}", json={"message": "مرحبا"})
        self.assertEqual(response.status_code, 503)
        self.assertIn("GEMINI_API_KEY", response.get_json()["error"])
        self.assertEqual(self.client.get(f"/api/conversations/{conversation_id}").get_json()["messages"], [])

    def test_gemini_retries_a_transient_503_once(self):
        busy = Mock(status_code=503, headers={})
        busy.json.return_value = {"error": {"message": "temporarily unavailable"}}
        success = Mock(status_code=200, headers={})
        success.json.return_value = {"candidates": [{"content": {"parts": [{"text": "OK"}]}}]}
        with self.app.app_context(), \
                patch("app.services.ai_provider.requests.post", side_effect=[busy, success]) as post, \
                patch("app.services.ai_provider.time.sleep") as sleep:
            answer = _post_json("https://example.invalid", "test-key", {"contents": []})
        self.assertEqual(answer, "OK")
        self.assertEqual(post.call_count, 2)
        sleep.assert_called_once()

    def test_persistent_gemini_503_has_an_actionable_message(self):
        busy = Mock(status_code=503, headers={})
        busy.json.return_value = {"error": {"message": "temporarily unavailable"}}
        with self.app.app_context(), \
                patch("app.services.ai_provider.requests.post", side_effect=[busy, busy]), \
                patch("app.services.ai_provider.time.sleep"):
            with self.assertRaises(AIProviderError) as raised:
                _post_json("https://example.invalid", "test-key", {"contents": []})
        self.assertEqual(raised.exception.status_code, 503)
        self.assertIn("هذا الرد صادر من خدمة Google", str(raised.exception))

    def test_gemini_429_is_retried_and_keeps_quota_status(self):
        self.app.config["GEMINI_MAX_RETRIES"] = 1
        limited = Mock(status_code=429, headers={})
        limited.json.return_value = {"error": {"message": "quota exceeded"}}
        with self.app.app_context(), \
                patch("app.services.ai_provider.requests.post", side_effect=[limited, limited]) as post, \
                patch("app.services.ai_provider.time.sleep") as sleep:
            with self.assertRaises(AIProviderError) as raised:
                _post_json("https://example.invalid/v1beta/models/gemini-test:generateContent", "test-key", {})
        self.assertEqual(post.call_count, 2)
        sleep.assert_called_once()
        self.assertEqual(raised.exception.status_code, 429)
        self.assertIn("حدّ الاستخدام", str(raised.exception))

    def test_gemini_transport_error_is_logged_without_api_key(self):
        secret = "never-log-this-test-key"
        self.app.config["GEMINI_MAX_RETRIES"] = 0
        with self.app.app_context(), \
                self.assertLogs("app.services.ai_provider", level="ERROR") as logs, \
                patch("app.services.ai_provider.requests.post",
                      side_effect=RequestsConnectionError(f"blocked socket for {secret}")):
            with self.assertRaises(AIProviderError) as raised:
                _post_json("https://example.invalid/v1beta/models/gemini-test:generateContent", secret, {})
        combined = "\n".join(logs.output)
        self.assertNotIn(secret, combined)
        self.assertIn("[REDACTED]", combined)
        self.assertIn("ConnectionError", combined)
        self.assertIn("saleh-ai.log", str(raised.exception))

    def test_gemini_request_omits_unsupported_temperature_setting(self):
        self.app.config["GEMINI_API_KEY"] = "test-key"
        self.app.config["GEMINI_MODEL"] = "gemini-3.5-flash-lite"
        with self.app.app_context(), patch("app.services.ai_provider._post_json", return_value="OK") as post:
            self.assertEqual(generate([], "test system", max_output_tokens=12), "OK")
        payload = post.call_args.args[2]
        self.assertEqual(payload["generationConfig"], {
            "maxOutputTokens": 12,
            "thinkingConfig": {"thinkingLevel": "minimal"},
        })
        self.assertIn("gemini-3.5-flash-lite", payload["systemInstruction"]["parts"][0]["text"])

    def test_gemini_falls_back_after_primary_model_503(self):
        self.app.config["GEMINI_API_KEY"] = "test-key"
        self.app.config["GEMINI_MODEL"] = "gemini-primary"
        self.app.config["GEMINI_FALLBACK_MODEL"] = "gemini-backup"
        busy = AIProviderError("busy", 503, provider_status=503)
        with self.app.app_context(), patch(
                "app.services.ai_provider._post_json", side_effect=[busy, "backup answer"]
        ) as post:
            result = generate([], "test", return_model=True)
        self.assertEqual(result, ("backup answer", "gemini-backup"))
        self.assertIn("/gemini-primary:generateContent", post.call_args_list[0].args[0])
        self.assertIn("/gemini-backup:generateContent", post.call_args_list[1].args[0])
        backup_payload = post.call_args_list[1].args[2]
        self.assertIn("gemini-backup", backup_payload["systemInstruction"]["parts"][0]["text"])

    def test_gemini_falls_back_after_primary_model_timeout(self):
        self.app.config["GEMINI_API_KEY"] = "test-key"
        self.app.config["GEMINI_MODEL"] = "gemini-primary"
        self.app.config["GEMINI_FALLBACK_MODEL"] = "gemini-backup"
        timeout = AIProviderError("timed out", 504)
        with self.app.app_context(), patch(
                "app.services.ai_provider._post_json", side_effect=[timeout, "backup answer"]
        ):
            result = generate([], "test", return_model=True)
        self.assertEqual(result, ("backup answer", "gemini-backup"))

    def test_invalid_upload_and_empty_speech_are_rejected(self):
        bad_image = self.client.post("/api/images/analyze", data={
            "image": (io.BytesIO(b"not an image"), "payload.exe"),
        }, content_type="multipart/form-data")
        self.assertEqual(bad_image.status_code, 400)
        missing_audio = self.client.post("/api/speech/transcribe", data={}, content_type="multipart/form-data")
        self.assertEqual(missing_audio.status_code, 400)
        empty_tts = self.client.post("/api/speech/tts", json={"text": ""})
        self.assertEqual(empty_tts.status_code, 400)

    def test_image_analysis_passes_a_bounded_request_and_returns_model(self):
        image = io.BytesIO()
        Image.new("RGB", (16, 16), (30, 80, 200)).save(image, format="PNG")
        with patch("app.routes.media.generate", return_value=("أزرق", "gemini-3.5-flash-lite")) as generate_mock:
            response = self.client.post("/api/images/analyze", data={
                "question": "ما اللون؟",
                "image": (io.BytesIO(image.getvalue()), "blue.png"),
            }, content_type="multipart/form-data")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json()["model"], "gemini-3.5-flash-lite")
        self.assertEqual(generate_mock.call_args.kwargs["max_output_tokens"], 768)
        conversation_id = response.get_json()["conversation_id"]
        detail = self.client.get(f"/api/conversations/{conversation_id}").get_json()
        self.assertEqual(detail["kind"], "image")
        self.assertEqual(detail["messages"][-1]["content"], "أزرق")
        self.assertEqual(detail["attachments"][0]["filename"], "blue.png")
        download = self.client.get(detail["attachments"][0]["url"], buffered=True)
        self.assertEqual(download.data, image.getvalue())
        download.close()

    def test_text_document_is_extracted_and_can_be_deleted(self):
        uploaded = self.client.post("/api/documents", data={
            "document": (io.BytesIO("محتوى محلي للاختبار".encode("utf-8")), "notes.txt"),
        }, content_type="multipart/form-data")
        self.assertEqual(uploaded.status_code, 201)
        document_id = uploaded.get_json()["id"]
        conversation_id = uploaded.get_json()["conversation_id"]
        detail = self.client.get(f"/api/documents/{document_id}").get_json()
        self.assertIn("محتوى محلي", detail["text_content"])
        with patch("app.routes.documents.generate", return_value=("ملخص الاختبار", "gemini-test")):
            action = self.client.post(f"/api/documents/{document_id}/actions", json={"action": "summary"})
        self.assertEqual(action.status_code, 200)
        operation = self.client.get(f"/api/conversations/{conversation_id}").get_json()
        self.assertEqual(operation["kind"], "document")
        self.assertEqual([m["role"] for m in operation["messages"]], ["user", "user", "model"])
        self.assertEqual(operation["messages"][-1]["content"], "ملخص الاختبار")
        self.assertIn("محتوى محلي", operation["document"]["text_content"])
        self.assertEqual(operation["attachments"][0]["filename"], "notes.txt")
        saved_file = self.client.get(operation["attachments"][0]["url"], buffered=True)
        self.assertIn("محتوى محلي", saved_file.data.decode("utf-8"))
        saved_file.close()

        restarted = create_app({
            "TESTING": True,
            "DATABASE": self.app.config["DATABASE"],
            "UPLOAD_DIR": self.app.config["UPLOAD_DIR"],
            "ATTACHMENTS_DIR": self.app.config["ATTACHMENTS_DIR"],
            "GEMINI_API_KEY": "",
        })
        with restarted.test_client() as restarted_client:
            restored = restarted_client.get(f"/api/conversations/{conversation_id}").get_json()
            self.assertEqual(restored["messages"][-1]["content"], "ملخص الاختبار")
            restored_file = restarted_client.get(restored["attachments"][0]["url"], buffered=True)
            self.assertEqual(restored_file.status_code, 200)
            restored_file.close()
        self.assertEqual(self.client.delete(f"/api/documents/{document_id}").status_code, 200)
        self.assertEqual(self.client.get(f"/api/documents/{document_id}").status_code, 404)
        self.assertEqual(self.client.get(f"/api/conversations/{conversation_id}").status_code, 404)

    def test_all_text_tools_create_individual_history_records(self):
        tool_names = ("summarize", "rewrite", "translate", "keywords", "explain-code", "debug-code", "quiz")
        with patch("app.routes.tools.generate", return_value="نتيجة محفوظة"):
            for tool in tool_names:
                response = self.client.post("/api/tools/run", json={"tool": tool, "text": "نص للاختبار", "language": "English"})
                self.assertEqual(response.status_code, 200, tool)
                conversation_id = response.get_json()["conversation_id"]
                detail = self.client.get(f"/api/conversations/{conversation_id}").get_json()
                self.assertEqual(detail["kind"], "tool")
                self.assertIn("نص للاختبار", detail["messages"][0]["content"])
                self.assertEqual(detail["messages"][1]["content"], "نتيجة محفوظة")
        self.assertEqual(len(self.client.get("/api/history?kind=tool").get_json()["conversations"]), len(tool_names))

    def test_detection_and_transcription_store_source_and_results(self):
        image = io.BytesIO()
        Image.new("RGB", (16, 16), (30, 80, 200)).save(image, format="PNG")
        source_image = image.getvalue()
        with patch("app.routes.media.detect", return_value=([{"label": "cat", "confidence": 0.9}], b"jpeg-output")):
            detected = self.client.post("/api/vision/detect", data={
                "image": (io.BytesIO(source_image), "cat.png"),
            }, content_type="multipart/form-data")
        self.assertEqual(detected.status_code, 200)
        det_id = detected.get_json()["conversation_id"]
        det = self.client.get(f"/api/conversations/{det_id}").get_json()
        self.assertEqual(det["kind"], "detection")
        self.assertIn('"cat"', det["messages"][-1]["content"])
        self.assertEqual(len(det["attachments"]), 2)
        output_file = self.client.get(det["attachments"][1]["url"], buffered=True)
        self.assertEqual(output_file.data, b"jpeg-output")
        output_file.close()

        with patch("app.routes.media.transcribe", return_value="تفريغ عربي للاختبار"):
            speech = self.client.post("/api/speech/transcribe", data={
                "audio": (io.BytesIO(b"test audio bytes"), "voice.wav"),
            }, content_type="multipart/form-data")
        self.assertEqual(speech.status_code, 200)
        speech_detail = self.client.get(f"/api/conversations/{speech.get_json()['conversation_id']}").get_json()
        self.assertEqual(speech_detail["kind"], "speech")
        self.assertEqual(speech_detail["messages"][-1]["content"], "تفريغ عربي للاختبار")
        self.assertEqual(speech_detail["attachments"][0]["filename"], "voice.wav")

    def test_tool_input_and_api_history_validation(self):
        invalid_tool = self.client.post("/api/tools/run", json={"tool": "unknown", "text": "x"})
        self.assertEqual(invalid_tool.status_code, 400)
        missing_key = self.client.post("/api/tools/run", json={"tool": "summarize", "text": "Some content"})
        self.assertEqual(missing_key.status_code, 503)
        cleared = self.client.delete("/api/history")
        self.assertEqual(cleared.status_code, 200)

    def test_interface_settings_are_persisted(self):
        saved = self.client.put("/api/settings", json={"language": "en", "theme": "light"})
        self.assertEqual(saved.status_code, 200)
        settings = self.client.get("/api/settings").get_json()
        self.assertEqual(settings["language"], "en")
        self.assertEqual(settings["theme"], "light")

    def test_tts_route_returns_mp3_when_service_succeeds(self):
        with patch("app.routes.media.make_mp3", return_value=io.BytesIO(b"ID3fake-audio")):
            response = self.client.post("/api/speech/tts", json={"text": "مرحباً", "language": "ar"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.mimetype, "audio/mpeg")
        conversation_id = int(response.headers["X-Operation-Id"])
        detail = self.client.get(f"/api/conversations/{conversation_id}").get_json()
        self.assertEqual(detail["kind"], "speech")
        self.assertIn("مرحباً", detail["messages"][0]["content"])
        self.assertEqual(detail["attachments"][0]["purpose"], "output")
        audio_file = self.client.get(detail["attachments"][0]["url"], buffered=True)
        self.assertEqual(audio_file.data, b"ID3fake-audio")
        audio_file.close()


if __name__ == "__main__":
    unittest.main()
