import os
import json
import re
from typing import Any, Dict
from dotenv import load_dotenv
from groq import Groq

load_dotenv()

_api_key = os.getenv("GROQ_API_KEY")
if not _api_key:
    raise RuntimeError("GROQ_API_KEY environment variable is not set")

client = Groq(api_key=_api_key)

MODEL = os.getenv("MODEL", "llama-3.1-8b-instant")


# -------------------------
# Helpers
# -------------------------
def _extract_json_candidate(text: str) -> str:
    """
    Try to extract a JSON object from messy model output:
    - removes ```json fences
    - finds first {...} block
    """
    if not text:
        return ""

    t = text.strip()

    # Remove code fences
    t = re.sub(r"^```(?:json)?\s*", "", t, flags=re.IGNORECASE)
    t = re.sub(r"\s*```$", "", t)

    # Already JSON
    if t.startswith("{") and t.endswith("}"):
        return t

    # Extract first {...}
    start = t.find("{")
    end = t.rfind("}")
    if start != -1 and end != -1 and end > start:
        return t[start:end + 1]

    return t


def _safe_json_loads(text: str) -> Dict[str, Any]:
    """
    Handles:
    - JSON
    - JSON inside string
    - JSON inside markdown
    - Extra text around JSON
    """
    if not text:
        return {}

    candidate = _extract_json_candidate(text)

    try:
        obj = json.loads(candidate)
        if isinstance(obj, str):
            try:
                obj2 = json.loads(obj)
                if isinstance(obj2, dict):
                    return obj2
            except Exception:
                pass
        if isinstance(obj, dict):
            return obj
    except Exception:
        pass

    try:
        obj = json.loads(text)
        if isinstance(obj, dict):
            return obj
        if isinstance(obj, str):
            obj2 = json.loads(obj)
            if isinstance(obj2, dict):
                return obj2
    except Exception:
        pass

    return {}


# -------------------------
# Main LLM call
# -------------------------
def call_llm(system_prompt: str, user_payload: dict) -> dict:
    msg = json.dumps(user_payload, ensure_ascii=False)

    response = client.chat.completions.create(
        model=MODEL,
        messages=[
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": msg},
        ],
        temperature=0.4,
    )

    content = (response.choices[0].message.content or "").strip()
    parsed = _safe_json_loads(content)

    # 1️⃣ Chatbot reply
    if isinstance(parsed, dict) and "aiReply" in parsed and isinstance(parsed["aiReply"], str):
        return {"aiReply": parsed["aiReply"].strip()}

    # 2️⃣ Prompt editor
    if isinstance(parsed, dict) and "prompt" in parsed and isinstance(parsed["prompt"], str):
        return {"prompt": parsed["prompt"].strip()}

    # 3️⃣ Evaluator
    if isinstance(parsed, dict) and "score" in parsed:
        try:
            parsed["score"] = int(parsed["score"])
        except Exception:
            pass
        if "notes" not in parsed:
            parsed["notes"] = ""
        return parsed

    # 4️⃣ Fallback
    return {"aiReply": content}
