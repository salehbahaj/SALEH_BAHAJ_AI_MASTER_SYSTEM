"""Gemini REST provider adapter with bounded retries for transient errors."""

import email.utils
import json
import logging
import random
import re
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone

from flask import current_app

logger = logging.getLogger(__name__)

try:
    import requests
except ImportError:  # Requests is installed from requirements.txt; urllib keeps basic runs diagnosable.
    requests = None


class AIProviderError(RuntimeError):
    def __init__(self, message, status_code=502, provider_status=None):
        super().__init__(message)
        self.status_code = status_code
        self.provider_status = provider_status


RETRYABLE_STATUSES = {408, 429, 500, 502, 503, 504}
MODEL_THINKING_LEVELS = {
    "gemini-3.5-flash-lite": "minimal",
    "gemini-3.6-flash": "minimal",
    "gemini-3.1-flash-lite": "minimal",
    "gemini-3.8-flash": "low",
}


def _json_body(raw):
    try:
        value = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError, AttributeError):
        return {}
    return value if isinstance(value, dict) else {}


def _provider_message(body):
    error = body.get("error", {})
    if not isinstance(error, dict):
        return "رفض مزود الذكاء الاصطناعي الطلب."
    message = error.get("message")
    return message[:500] if isinstance(message, str) and message else "رفض مزود الذكاء الاصطناعي الطلب."


def _safe_detail(value, secret=""):
    detail = str(value).replace("\r", " ").replace("\n", " ")
    if secret:
        detail = detail.replace(secret, "[REDACTED]")
    return detail[:500]


def _model_from_url(url):
    return url.rsplit("/models/", 1)[-1].split(":", 1)[0][:100]


def _friendly_provider_error(status, provider_message):
    if status == 503:
        return (
            "خدمة Gemini مشغولة حالياً ولم تتمكن من إكمال الطلب. جرّب مرة أخرى بعد دقائق. "
            "هذا الرد صادر من خدمة Google وليس من التطبيق. "
            f"تفاصيل Google: {provider_message[:350]}"
        )
    if status == 429:
        return (
            "رفضت Gemini الطلب بسبب حدّ الاستخدام أو سرعة الطلبات. راجع الحصة وحدود المشروع في Google AI Studio. "
            f"تفاصيل Google: {provider_message[:350]}"
        )
    if status in {401, 403}:
        return f"لم تقبل Google مفتاح Gemini أو صلاحيات المشروع. راجع إعداد المفتاح في Google AI Studio. التفاصيل: {provider_message[:350]}"
    if status == 404:
        return f"نموذج Gemini غير متاح لهذا المفتاح أو اسمه غير صحيح. راجع GEMINI_MODEL في ملف .env. التفاصيل: {provider_message[:350]}"
    return provider_message


def _retry_delay(headers, body, attempt):
    """Honor short provider retry hints, with a small bounded exponential fallback."""
    delay = None
    retry_after = headers.get("Retry-After") if headers else None
    if retry_after:
        try:
            delay = float(retry_after)
        except (TypeError, ValueError):
            try:
                retry_at = email.utils.parsedate_to_datetime(retry_after)
                if retry_at.tzinfo is None:
                    retry_at = retry_at.replace(tzinfo=timezone.utc)
                delay = (retry_at - datetime.now(timezone.utc)).total_seconds()
            except (TypeError, ValueError, OverflowError):
                pass

    if delay is None:
        error = body.get("error", {})
        details = error.get("details", []) if isinstance(error, dict) else []
        if isinstance(details, list):
            for detail in details:
                if not isinstance(detail, dict):
                    continue
                retry_value = detail.get("retryDelay")
                if isinstance(retry_value, str):
                    match = re.fullmatch(r"\s*(\d+(?:\.\d+)?)s\s*", retry_value)
                    if match:
                        delay = float(match.group(1))
                        break

    if delay is None:
        delay = min(1.0 * (2 ** attempt), 4.0)
    return min(max(delay, 0.0), 5.0) + random.uniform(0.0, 0.25)


def _post_json(url, api_key, payload, timeout=None):
    """Call Gemini, retrying once by default on a transient HTTP response."""
    headers = {"Content-Type": "application/json", "x-goog-api-key": api_key}
    if timeout is None:
        timeout = current_app.config.get("GEMINI_TIMEOUT_SECONDS", 90)
    try:
        timeout = min(max(float(timeout), 5.0), 300.0)
    except (TypeError, ValueError):
        timeout = 90.0
    retries = current_app.config.get("GEMINI_MAX_RETRIES", 1)
    try:
        retries = min(max(int(retries), 0), 2)
    except (TypeError, ValueError):
        retries = 1

    for attempt in range(retries + 1):
        status = 0
        response_headers = {}
        model_name = _model_from_url(url)
        if requests is not None:
            try:
                response = requests.post(url, headers=headers, json=payload, timeout=timeout)
            except requests.Timeout as exc:
                logger.warning(
                    "Gemini timeout model=%s attempt=%s/%s detail=%s",
                    model_name, attempt + 1, retries + 1, _safe_detail(exc, api_key),
                )
                if attempt < retries:
                    delay = _retry_delay({}, {}, attempt)
                    logger.info("Retrying Gemini after timeout in %.2f seconds (model=%s)", delay, model_name)
                    time.sleep(delay)
                    continue
                raise AIProviderError("انتهت مهلة الاتصال بخدمة Gemini. قلّص محتوى الملف أو أعد المحاولة لاحقاً.", 504) from exc
            except requests.RequestException as exc:
                logger.error(
                    "Gemini transport failure model=%s attempt=%s/%s type=%s detail=%s",
                    model_name, attempt + 1, retries + 1, type(exc).__name__, _safe_detail(exc, api_key),
                )
                if attempt < retries:
                    delay = _retry_delay({}, {}, attempt)
                    logger.info("Retrying Gemini after transport failure in %.2f seconds (model=%s)", delay, model_name)
                    time.sleep(delay)
                    continue
                raise AIProviderError("تعذر الاتصال بخدمة Gemini. راجع سجل instance/saleh-ai.log للتفاصيل.", 502) from exc
            status = response.status_code
            response_headers = response.headers
            try:
                body = response.json()
                if not isinstance(body, dict):
                    body = {}
            except ValueError:
                body = {}
        else:
            request = urllib.request.Request(
                url, data=json.dumps(payload).encode("utf-8"), headers=headers, method="POST"
            )
            try:
                with urllib.request.urlopen(request, timeout=timeout) as response:
                    status = response.status
                    response_headers = response.headers
                    body = _json_body(response.read())
            except urllib.error.HTTPError as exc:
                status = exc.code
                response_headers = exc.headers or {}
                body = _json_body(exc.read())
            except (TimeoutError, urllib.error.URLError) as exc:
                reason = getattr(exc, "reason", None)
                timed_out = isinstance(exc, TimeoutError) or isinstance(reason, TimeoutError)
                logger.warning(
                    "Gemini transport failure model=%s attempt=%s/%s type=%s detail=%s",
                    model_name, attempt + 1, retries + 1, type(exc).__name__,
                    _safe_detail(reason if reason is not None else exc, api_key),
                )
                if attempt < retries:
                    delay = _retry_delay({}, {}, attempt)
                    logger.info("Retrying Gemini after transport failure in %.2f seconds (model=%s)", delay, model_name)
                    time.sleep(delay)
                    continue
                if timed_out:
                    raise AIProviderError("انتهت مهلة الاتصال بخدمة Gemini. قلّص محتوى الملف أو أعد المحاولة لاحقاً.", 504) from exc
                raise AIProviderError("تعذر الاتصال بخدمة Gemini. راجع سجل instance/saleh-ai.log للتفاصيل.", 502) from exc

        if status < 200 or status >= 300:
            provider_message = _safe_detail(_provider_message(body), api_key)
            logger.warning(
                "Gemini HTTP error status=%s model=%s attempt=%s/%s detail=%s",
                status, model_name, attempt + 1, retries + 1, provider_message,
            )
            if status in RETRYABLE_STATUSES and attempt < retries:
                delay = _retry_delay(response_headers, body, attempt)
                logger.info("Retrying Gemini after HTTP %s in %.2f seconds (model=%s)", status, delay, model_name)
                time.sleep(delay)
                continue
            app_status = 429 if status == 429 else (504 if status in {408, 504} else (503 if status >= 500 else 502))
            raise AIProviderError(
                _friendly_provider_error(status, provider_message), app_status, provider_status=status
            )

        candidates = body.get("candidates") or []
        if not candidates:
            raise AIProviderError("لم يُرجع النموذج إجابة. تحقق من اسم النموذج وصلاحية المفتاح.", 502)
        parts = candidates[0].get("content", {}).get("parts", [])
        answer = "\n".join(part.get("text", "") for part in parts if isinstance(part.get("text"), str)).strip()
        if not answer:
            raise AIProviderError("لم يُرجع النموذج إجابة نصية.", 502)
        return answer

    raise AIProviderError("تعذر إكمال طلب Gemini.", 502)


def _generate_with_model(contents, system_instruction, api_key, model, max_output_tokens):
    model = model.strip()
    if not model or any(char not in "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-_." for char in model):
        raise AIProviderError("اسم نموذج Gemini غير صالح.", 400)
    identity_instruction = (
        f"معلومة تشغيل موثوقة: نموذج Gemini المستخدم لهذا الطلب هو {model}. "
        "إذا سُئلت عن اسم النموذج، اذكر هذا الاسم حرفياً ولا تخمّن إصداراً أو نموذجاً آخر."
    )
    effective_system_instruction = f"{system_instruction.rstrip()}\n\n{identity_instruction}"
    generation_config = {"maxOutputTokens": max_output_tokens}
    thinking_level = MODEL_THINKING_LEVELS.get(model)
    if thinking_level:
        generation_config["thinkingConfig"] = {"thinkingLevel": thinking_level}
    payload = {
        "systemInstruction": {"parts": [{"text": effective_system_instruction}]},
        "contents": contents,
        "generationConfig": generation_config,
    }
    url = f"{current_app.config['GEMINI_API_BASE']}/{model}:generateContent"
    return _post_json(url, api_key, payload)


def generate(contents, system_instruction, model=None, max_output_tokens=4096, return_model=False):
    api_key = current_app.config.get("GEMINI_API_KEY", "").strip()
    if not api_key:
        raise AIProviderError(
            "خدمة Gemini غير مهيأة. أضف GEMINI_API_KEY إلى ملف .env ثم أعد تشغيل التطبيق.", 503
        )
    primary_model = (model or current_app.config["GEMINI_MODEL"]).strip()
    fallback_model = current_app.config.get("GEMINI_FALLBACK_MODEL", "").strip()
    try:
        answer = _generate_with_model(contents, system_instruction, api_key, primary_model, max_output_tokens)
        used_model = primary_model
    except AIProviderError as primary_error:
        if primary_error.status_code not in {503, 504} or not fallback_model or fallback_model == primary_model:
            raise
        try:
            answer = _generate_with_model(contents, system_instruction, api_key, fallback_model, max_output_tokens)
            used_model = fallback_model
        except AIProviderError as fallback_error:
            raise AIProviderError(
                f"تعذر النموذج الأساسي والاحتياطي. الأساسي: {primary_error} الاحتياطي: {fallback_error}",
                fallback_error.status_code,
                provider_status=fallback_error.provider_status,
            ) from fallback_error
    return (answer, used_model) if return_model else answer
