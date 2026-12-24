from __future__ import annotations

PRESETS: dict[str, dict[str, str]] = {
    "Mistral": {
        "base": "https://api.mistral.ai/v1",
        "vision": "pixtral-large-latest",
        "text": "mistral-large-latest",
    },
    "Gemini": {
        "base": "https://generativelanguage.googleapis.com/v1beta/openai",
        "vision": "gemini-2.0-flash",
        "text": "gemini-2.0-flash",
    },
    "OpenAI": {
        "base": "https://api.openai.com/v1",
        "vision": "gpt-4o-mini",
        "text": "gpt-4o-mini",
    },
    "OpenRouter": {
        "base": "https://openrouter.ai/api/v1",
        "vision": "google/gemini-2.0-flash-001",
        "text": "google/gemini-2.0-flash-001",
    },
    "Lokal (Ollama)": {
        "base": "http://127.0.0.1:11434/v1",
        "vision": "llava",
        "text": "llama3.1",
    },
    "Manual": {
        "base": "",
        "vision": "",
        "text": "",
    },
}

VOICES = {
    "Ardi (pria)": "id-ID-ArdiNeural",
    "Gadis (wanita)": "id-ID-GadisNeural",
}


def preset(name: str) -> dict[str, str]:
    return PRESETS.get(name, PRESETS["Manual"])
