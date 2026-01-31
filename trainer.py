import json
from typing import List, Dict, Any


def load_conversations(path: str = "conversations.json") -> List[Dict[str, Any]]:
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def build_samples(path: str = "conversations.json") -> List[Dict[str, Any]]:
    """
    Convert conversations.json into supervised learning samples.

    Output per sample:
    - clientSequence: consecutive inbound client messages
    - consultantReply: next consecutive outbound consultant messages (ground truth)
    - chatHistory: all prior messages as role-based list
    """
    data = load_conversations(path)
    samples: List[Dict[str, Any]] = []

    for convo_obj in data:
        convo = convo_obj.get("conversation", [])
        if not convo:
            continue

        # ensure chronological order
        convo = sorted(convo, key=lambda m: m.get("timestamp", 0))

        history: List[Dict[str, str]] = []
        i = 0

        while i < len(convo):
            msg = convo[i]

            # skip until client message
            if msg.get("direction") != "in":
                if msg.get("text"):
                    history.append({
                        "role": "consultant",
                        "message": msg["text"].strip()
                    })
                i += 1
                continue

            # 1️⃣ collect client sequence
            client_msgs = []
            while i < len(convo) and convo[i].get("direction") == "in":
                text = convo[i].get("text", "").strip()
                if text and text != "[Non-text message]":
                    client_msgs.append(text)
                i += 1

            client_sequence = " ".join(client_msgs).strip()

            # 2️⃣ collect consultant reply
            consultant_msgs = []
            while i < len(convo) and convo[i].get("direction") == "out":
                text = convo[i].get("text", "").strip()
                if text:
                    consultant_msgs.append(text)
                i += 1

            consultant_reply = " ".join(consultant_msgs).strip()

            # only create valid training samples
            if client_sequence and consultant_reply:
                samples.append({
                    "contactId": convo_obj.get("contact_id"),
                    "scenario": convo_obj.get("scenario"),
                    "clientSequence": client_sequence,
                    "consultantReply": consultant_reply,
                    "chatHistory": history.copy(),
                })

            # update history
            for t in client_msgs:
                history.append({"role": "client", "message": t})
            for t in consultant_msgs:
                history.append({"role": "consultant", "message": t})

    return samples


if __name__ == "__main__":
    samples = build_samples()
    print(f"samples generated: {len(samples)}")
    if samples:
        import pprint
        pprint.pprint(samples[0])
