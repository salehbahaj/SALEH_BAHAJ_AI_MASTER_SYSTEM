"""Validated upload and document text extraction helpers."""

from io import BytesIO
from pathlib import Path

from werkzeug.utils import secure_filename

IMAGE_TYPES = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp"}
AUDIO_EXTENSIONS = {".wav", ".mp3", ".m4a", ".ogg", ".webm", ".mp4", ".mpeg", ".mpga", ".flac"}
DOCUMENT_TYPES = {".pdf", ".docx", ".txt"}


class UploadError(ValueError):
    pass


def require_upload(file, allowed_extensions, max_bytes):
    if file is None or not file.filename:
        raise UploadError("اختر ملفاً أولاً.")
    filename = secure_filename(file.filename)
    suffix = Path(filename).suffix.lower()
    if not filename or suffix not in allowed_extensions:
        raise UploadError("نوع الملف غير مدعوم.")
    raw = file.stream.read(max_bytes + 1)
    file.stream.seek(0)
    if not raw:
        raise UploadError("الملف فارغ.")
    if len(raw) > max_bytes:
        raise UploadError(f"حجم الملف يتجاوز الحد المسموح ({max_bytes // (1024 * 1024)} ميغابايت).")
    return filename, suffix, raw


def validate_image_bytes(raw, suffix):
    try:
        from PIL import Image
        with Image.open(BytesIO(raw)) as image:
            image.verify()
            mime = Image.MIME.get(image.format)
            dimensions = image.size
    except ImportError as exc:
        raise UploadError("تثبيت Pillow مطلوب للتحقق من الصور.") from exc
    except Exception as exc:
        raise UploadError("تعذر قراءة الصورة. اختر PNG أو JPG أو WEBP سليماً.") from exc
    if mime != IMAGE_TYPES.get(suffix):
        raise UploadError("امتداد الملف لا يطابق محتوى الصورة.")
    if dimensions[0] * dimensions[1] > 40_000_000:
        raise UploadError("دقة الصورة كبيرة جداً. اختر صورة أصغر من 40 ميغابكسل.")
    return {"mime_type": mime, "width": dimensions[0], "height": dimensions[1]}


def extract_document_text(filename, suffix, raw):
    if suffix == ".txt":
        try:
            text = raw.decode("utf-8-sig")
        except UnicodeDecodeError:
            text = raw.decode("cp1256", errors="replace")
    elif suffix == ".pdf":
        try:
            from pypdf import PdfReader
        except ImportError as exc:
            raise UploadError("قارئ PDF غير مثبت. ثبّت متطلبات المشروع من requirements.txt.") from exc
        try:
            reader = PdfReader(BytesIO(raw), strict=False)
            if reader.is_encrypted:
                raise UploadError("ملفات PDF المحمية بكلمة مرور غير مدعومة.")
            pages = []
            for page_number, page in enumerate(reader.pages, 1):
                page_text = (page.extract_text(extraction_mode="layout") or "").strip()
                if page_text:
                    pages.append(f"[الصفحة {page_number}]\n{page_text}")
            text = "\n\n".join(pages)
        except UploadError:
            raise
        except Exception as exc:
            raise UploadError("تعذر استخراج النص من ملف PDF.") from exc
    else:
        try:
            from docx import Document
        except ImportError as exc:
            raise UploadError("قارئ DOCX غير مثبت. ثبّت متطلبات المشروع من requirements.txt.") from exc
        try:
            document = Document(BytesIO(raw))
            blocks = [paragraph.text.strip() for paragraph in document.paragraphs if paragraph.text.strip()]
            for table in document.tables:
                for row in table.rows:
                    cells = [cell.text.strip() for cell in row.cells]
                    if any(cells):
                        blocks.append(" | ".join(cells))
            text = "\n".join(blocks)
        except Exception as exc:
            raise UploadError("تعذر قراءة مستند Word.") from exc

    text = text.strip()
    if not text:
        raise UploadError("لم يُعثر على نص قابل للاستخراج. قد يكون PDF مصوراً ويحتاج إلى OCR.")
    if len(text) > 180_000:
        text = text[:180_000]
    return text
