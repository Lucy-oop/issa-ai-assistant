# ISSA AI Assistant

A lightweight AI-powered backend service that answers visa-related questions using a large language model (LLM).  
This project is deployed on Render and uses Groq’s LLaMA 3.1 model.

---

## 🚀 Live API

**Base URL:**  
https://issa-ai-assistant.onrender.com

---

## 📌 Endpoint

### POST `/generate-reply`

Generates an AI response based on the user’s input and chat history.

#### Request Body
```json
{
  "clientSequence": "Can I apply from Vietnam?",
  "chatHistory": []
}
