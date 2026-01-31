import os
import re
import difflib
from flask import Flask, request, jsonify
from dotenv import load_dotenv

load_dotenv()

from db import (
    init_db,
    get_prompt,
    set_prompt,
    get_prompt_versions,
    rollback_prompt,
)
from prompts import BASE_PROMPT, EDITOR_PROMPT, EVAL_PROMPT
from llm import call_llm
from trainer import build_samples

app = Flask(__name__)

# -------------------------
# Init DB + base prompt
# -------------------------
init_db()
if not get_prompt("base_prompt"):
    set_prompt(BASE_PROMPT, "base_prompt")


# -------------------------
# Helpers
# -------------------------
def looks_like_bad_prompt(p: str) -> bool:
    if not p or len(p) < 200:
        return True

    if "Return JSON ONLY" not in p or '"aiReply"' not in p:
        return True

    forbidden_phrases = [
        "You're an",
        "You are an",
        "You're in",
        "Now, let's",
        "Here are the documents",
        "Can you confirm",
        "Awesome",
        "Bali",
        "Indonesia",
        "🇹🇭",
    ]
    return any(bad in p for bad in forbidden_phrases)


def score_reply(predicted_reply: str, consultant_reply: str) -> dict:
    payload = {
        "predictedReply": predicted_reply,
        "consultantReply": consultant_reply
    }
    out = call_llm(EVAL_PROMPT, payload)

    score = out.get("score", 0)
    notes = out.get("notes", "")

    try:
        score = int(score)
    except Exception:
        score = 0

    if score:
        score = max(1, min(score, 10))

    return {"score": score, "notes": notes}


def maybe_accept_prompt_edit(current_prompt: str, edited_prompt: str, sample: dict, old_predicted: str) -> dict:
    if looks_like_bad_prompt(edited_prompt):
        return {
            "accepted": False,
            "reason": "Edited prompt failed basic checks",
            "oldScore": None,
            "newScore": None,
            "newPredicted": None
        }

    consultant_reply = sample["consultantReply"]

    old_eval = score_reply(old_predicted, consultant_reply)

    new_predicted = call_llm(edited_prompt, {
        "clientSequence": sample["clientSequence"],
        "chatHistory": sample["chatHistory"]
    }).get("aiReply", "")

    new_eval = score_reply(new_predicted, consultant_reply)

    accepted = False
    if old_eval["score"] and new_eval["score"]:
        accepted = (new_eval["score"] >= old_eval["score"] + 1)

    return {
        "accepted": accepted,
        "reason": f"old={old_eval['score']} new={new_eval['score']}",
        "oldScore": old_eval["score"],
        "newScore": new_eval["score"],
        "oldNotes": old_eval["notes"],
        "newNotes": new_eval["notes"],
        "newPredicted": new_predicted
    }


# -------------------------
# Routes
# -------------------------
@app.get("/")
def health():
    return jsonify({"ok": True})


@app.get("/debug")
def debug():
    prompt = get_prompt("base_prompt") or ""
    return jsonify({
        "model": os.getenv("MODEL", ""),
        "promptLength": len(prompt),
        "promptPreview": prompt[:300]
    })


@app.get("/prompt-versions")
def prompt_versions():
    versions = get_prompt_versions("base_prompt", limit=10)
    return jsonify([
        {
            "id": v["id"],
            "created_at": v["created_at"],
            "length": len(v["prompt"])
        }
        for v in versions
    ])


@app.get("/prompt-diff")
def prompt_diff():
    versions = get_prompt_versions("base_prompt", limit=2)
    if len(versions) < 2:
        return jsonify({"error": "Not enough prompt versions to diff"}), 400

    latest = versions[0]["prompt"].splitlines()
    previous = versions[1]["prompt"].splitlines()

    diff = list(difflib.unified_diff(
        previous,
        latest,
        fromfile=f"previous_{versions[1]['id']}",
        tofile=f"latest_{versions[0]['id']}",
        lineterm=""
    ))

    return jsonify({
        "latestVersionId": versions[0]["id"],
        "previousVersionId": versions[1]["id"],
        "diff": diff
    })


@app.post("/prompt-rollback")
def prompt_rollback():
    data = request.get_json() or {}
    version_id = data.get("versionId")

    if not version_id:
        return jsonify({"error": "versionId required"}), 400

    restored = rollback_prompt(int(version_id), "base_prompt")
    if not restored:
        return jsonify({"error": "version not found"}), 404

    return jsonify({
        "rolledBackTo": int(version_id),
        "promptLength": len(restored)
    })


@app.post("/generate-reply")
def generate_reply():
    data = request.get_json() or {}
    prompt = get_prompt("base_prompt") or BASE_PROMPT
    out = call_llm(prompt, data)
    return jsonify({"aiReply": out.get("aiReply", "")})


@app.post("/improve-ai")
def improve_ai():
    data = request.get_json() or {}
    prompt = get_prompt("base_prompt") or BASE_PROMPT

    predicted = call_llm(prompt, {
        "clientSequence": data.get("clientSequence", ""),
        "chatHistory": data.get("chatHistory", [])
    }).get("aiReply", "")

    edit_payload = {
        "existingPrompt": prompt,
        "clientSequence": data.get("clientSequence", ""),
        "chatHistory": data.get("chatHistory", []),
        "consultantReply": data.get("consultantReply", ""),
        "predictedReply": predicted,
    }
    edited = call_llm(EDITOR_PROMPT, edit_payload).get("prompt", prompt)

    sample = {
        "clientSequence": data.get("clientSequence", ""),
        "chatHistory": data.get("chatHistory", []),
        "consultantReply": data.get("consultantReply", "")
    }
    gate = maybe_accept_prompt_edit(prompt, edited, sample, predicted)

    final_prompt = prompt
    if gate["accepted"]:
        final_prompt = edited
        set_prompt(final_prompt, "base_prompt")

    return jsonify({
        "predictedReply": predicted,
        "updatedPrompt": final_prompt,
        "accepted": gate["accepted"],
        "oldScore": gate["oldScore"],
        "newScore": gate["newScore"],
        "oldNotes": gate.get("oldNotes", ""),
        "newNotes": gate.get("newNotes", ""),
        "newPredictedReply": gate.get("newPredicted", ""),
        "reason": gate.get("reason", "")
    })


# ✅ CLEAN MANUAL UPDATE (THIS IS THE CHANGE)
@app.post("/improve-ai-manually")
def improve_ai_manually():
    data = request.get_json() or {}
    prompt = get_prompt("base_prompt") or BASE_PROMPT
    instructions = (data.get("instructions", "") or "").strip()

    old_marker = "\n\nManual update:\n"
    new_marker = "\n\nManual updates:\n"

    # 1) Convert old header -> new header
    if old_marker in prompt:
        prompt = prompt.replace(old_marker, new_marker)

    # 2) Ensure at least one Manual updates section exists
    if new_marker not in prompt:
        prompt += new_marker

    # 3) Merge duplicate Manual updates sections into one
    parts = prompt.split(new_marker)
    if len(parts) > 2:
        head = parts[0]
        blocks = parts[1:]  # everything after the first marker
        merged = "\n".join(b.strip() for b in blocks if b.strip())
        prompt = head + new_marker + merged.strip() + "\n"

    # 4) Append newest instruction as bullet (avoid duplicates if empty)
    if instructions:
        # prevent accidental duplicate exact bullet
        bullet = f"- {instructions}"
        if bullet not in prompt:
            if not prompt.endswith("\n"):
                prompt += "\n"
            prompt += bullet + "\n"

    set_prompt(prompt, "base_prompt")
    return jsonify({"updatedPrompt": prompt})




@app.post("/train-on-samples")
def train_on_samples():
    data = request.get_json() or {}
    limit = int(data.get("numSamples", 5))

    samples = build_samples()[:limit]
    prompt = get_prompt("base_prompt") or BASE_PROMPT

    training_log = []
    accepted_count = 0

    for s in samples:
        predicted = call_llm(prompt, {
            "clientSequence": s["clientSequence"],
            "chatHistory": s["chatHistory"]
        }).get("aiReply", "")

        edit_payload = {
            "existingPrompt": prompt,
            "clientSequence": s["clientSequence"],
            "chatHistory": s["chatHistory"],
            "consultantReply": s["consultantReply"],
            "predictedReply": predicted,
        }

        edited = call_llm(EDITOR_PROMPT, edit_payload).get("prompt", prompt)

        gate = maybe_accept_prompt_edit(prompt, edited, s, predicted)
        if gate["accepted"]:
            prompt = edited
            accepted_count += 1

        training_log.append({
            "scenario": s.get("scenario"),
            "clientSequence": s["clientSequence"],
            "predictedReply": predicted,
            "accepted": gate["accepted"],
            "oldScore": gate["oldScore"],
            "newScore": gate["newScore"],
        })

    set_prompt(prompt, "base_prompt")

    return jsonify({
        "trainedOn": len(samples),
        "acceptedEdits": accepted_count,
        "updatedPrompt": prompt,
        "examples": training_log[:3]
    })


@app.post("/score-lead")
def score_lead():
    data = request.get_json() or {}
    text = (
        data.get("clientSequence", "") + " " +
        " ".join(m.get("message", "") for m in data.get("chatHistory", []))
    ).lower()

    score = 1
    reasons = []

    if any(w in text for w in ["today", "asap", "urgent", "soon"]):
        score += 3
        reasons.append("Urgent timing")

    if any(w in text for w in ["price", "cost", "fee", "how much"]):
        score += 2
        reasons.append("Asking about price")

    if any(w in text for w in ["american", "canadian", "british", "passport"]):
        score += 2
        reasons.append("Nationality provided")

    if any(w in text for w in ["apply from", "embassy", "consulate", "jakarta", "singapore"]):
        score += 2
        reasons.append("Application location provided")

    if any(w in text for w in ["remote", "work online", "dtv", "muay", "course"]):
        score += 1
        reasons.append("Clear DTV intent")

    return jsonify({
        "score": min(score, 10),
        "reasons": reasons
    })


if __name__ == "__main__":
    app.run(port=5001, debug=True, use_reloader=False)
