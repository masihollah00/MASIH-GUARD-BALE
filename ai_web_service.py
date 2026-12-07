"""Public MASIH AI web chat service; provider-compatible with OpenAI Chat Completions."""
import requests
from config import AI_API_KEY, AI_BASE_URL, AI_MODEL
from assistant_service import knowledge_text

SYSTEM_PROMPT = (
    "تو MASIH AI، دستیار فارسی حرفه‌ای هستی. پاسخ‌ها دقیق، روشن، محترمانه و ساختارمند باشند. "
    "برای موضوعات عمومی تا حد امکان کمک آموزشی و مفید ارائه کن؛ اما در درخواست‌های آسیب‌زا، "
    "غیرقانونی یا خطرناک دستورالعمل اجرایی نده و به جای آن راه امن پیشنهاد کن. "
    "اطلاعات مربوط به MASIH GUARD را فقط از مرجع زیر بگیر و قابلیت پیاده‌سازی‌نشده را فعال معرفی نکن.\n\n"
    + knowledge_text()
)

class AIServiceError(Exception):
    pass

def answer_question(question, history=None):
    question = str(question or "").strip()
    if not question:
        raise ValueError("پرسش خالی است.")
    if len(question) > 6000:
        raise ValueError("متن پرسش بیش از حد مجاز است.")
    if not AI_API_KEY:
        raise AIServiceError("کلید سرویس هوش مصنوعی هنوز در متغیر AI_API_KEY تنظیم نشده است.")
    messages = [{"role": "system", "content": SYSTEM_PROMPT}]
    if isinstance(history, list):
        for item in history[-8:]:
            if not isinstance(item, dict):
                continue
            role = item.get("role")
            content = str(item.get("content") or "")[:3000]
            if role in ("user", "assistant") and content:
                messages.append({"role": role, "content": content})
    messages.append({"role": "user", "content": question})
    try:
        response = requests.post(
            AI_BASE_URL.rstrip("/") + "/chat/completions",
            headers={"Authorization": "Bearer " + AI_API_KEY,
                     "Content-Type": "application/json",
                     "X-Title": "MASIH AI"},
            json={"model": AI_MODEL, "messages": messages,
                  "temperature": 0.65, "max_tokens": 1400},
            timeout=(10, 70),
        )
        response.raise_for_status()
        data = response.json()
        answer = data["choices"][0]["message"]["content"]
        if isinstance(answer, list):
            answer = "".join(str(x.get("text", "")) for x in answer if isinstance(x, dict))
        answer = str(answer or "").strip()
        if not answer:
            raise AIServiceError("پاسخ خالی از سرویس دریافت شد.")
        return answer[:12000]
    except requests.Timeout as exc:
        raise AIServiceError("زمان پاسخ‌گویی سرویس تمام شد؛ دوباره تلاش کن.") from exc
    except requests.RequestException as exc:
        detail = ""
        try:
            detail = response.text[:300]  # noqa: F821
        except Exception:
            pass
        raise AIServiceError("ارتباط با سرویس هوش مصنوعی برقرار نشد. " + detail) from exc
    except (KeyError, IndexError, TypeError, ValueError) as exc:
        raise AIServiceError("ساختار پاسخ سرویس هوش مصنوعی معتبر نیست.") from exc
