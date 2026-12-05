from flask import Blueprint, jsonify, request

from app.models import repository
from app.services.ai_provider import AIProviderError, generate
from app.services.history_service import record_operation

tools_bp = Blueprint("tools", __name__)

PROMPTS = {
    "summarize": "لخّص النص التالي بإيجاز مع الحفاظ على الأفكار الأساسية.",
    "rewrite": "أعد صياغة النص التالي مع الحفاظ على معناه. استخدم نبرة واضحة ومناسبة.",
    "translate": "ترجم النص التالي إلى اللغة المطلوبة بدقة: ",
    "keywords": "استخرج الكلمات المفتاحية الأهم من النص، مع سبب قصير لكل كلمة.",
    "explain-code": "اشرح الكود التالي خطوة بخطوة، واذكر ما يفعله وأي افتراضات واضحة.",
    "debug-code": "راجع الكود التالي بحثاً عن أخطاء. اشرح السبب واقترح تصحيحاً، ولا تدّعِ تشغيله.",
    "quiz": "أنشئ خمسة أسئلة متنوعة مع الإجابات الصحيحة من النص فقط.",
}


@tools_bp.post("/tools/run")
def run_tool():
    data = request.get_json(silent=True) or {}
    tool = data.get("tool")
    text = data.get("text", "")
    if tool not in PROMPTS:
        return jsonify({"error": "الأداة المطلوبة غير معروفة."}), 400
    if not isinstance(text, str) or not text.strip():
        return jsonify({"error": "أدخل نصاً أو كوداً للمعالجة."}), 400
    if len(text) > 30_000:
        return jsonify({"error": "النص طويل جداً. الحد الأقصى 30 ألف حرف."}), 413
    prompt = PROMPTS[tool]
    if tool == "translate":
        prompt += str(data.get("language", "الإنجليزية")) + "\n\n"
    try:
        result = generate([{"role": "user", "parts": [{"text": prompt + "\n\n" + text}]}],
                          "نفّذ طلب المستخدم للنص المرفق. أجب بلغة المستخدم متى أمكن، ولا تختلق معلومات.",
                          max_output_tokens=5000)
    except AIProviderError as exc:
        return jsonify({"error": str(exc)}), exc.status_code
    tool_titles = {"summarize": "تلخيص نص", "rewrite": "إعادة صياغة", "translate": "ترجمة",
                   "keywords": "استخراج كلمات مفتاحية", "explain-code": "شرح كود",
                   "debug-code": "مراجعة كود", "quiz": "إنشاء اختبار"}
    instruction = prompt + (str(data.get("language", "الإنجليزية")) + "\n\n" if tool == "translate" else "\n\n")
    conversation_id = record_operation("tool", tool_titles[tool], instruction + text, result,
                                       metadata={"tool": tool, "language": data.get("language")})
    repository.log_activity("أداة مساعدة", tool)
    return jsonify({"result": result, "conversation_id": conversation_id})
