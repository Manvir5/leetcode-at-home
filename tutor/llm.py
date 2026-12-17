"""The LLM layer: one function, prompt in, text out.

It speaks the OpenAI chat format, which llama.cpp's `llama-server` and most
hosted providers accept. Which one it talks to is decided by three settings
in config.py: base URL, API key, model name.
"""

import requests

from tutor import config


class LLMError(Exception):
    """The LLM call failed. The message is written to be shown to the user."""


def ask_llm(prompt):
    """Send one prompt and return the model's reply as text."""
    url = config.LLM_BASE_URL.rstrip("/") + "/chat/completions"
    headers = {}
    if config.LLM_API_KEY:
        headers["Authorization"] = f"Bearer {config.LLM_API_KEY}"
    body = {
        "model": config.LLM_MODEL,
        "messages": [{"role": "user", "content": prompt}],
    }

    try:
        # timeout=(5, 300): give up after 5 s if nothing answers at that
        # address, but allow a slow local model 300 s to write its reply.
        response = requests.post(url, json=body, headers=headers, timeout=(5, 300))
    except requests.exceptions.ConnectionError:
        raise LLMError(
            f"Cannot reach the LLM server at {config.LLM_BASE_URL}.\n"
            "Start llama-server, or set TUTOR_LLM_BASE_URL to a server that is running."
        ) from None
    except requests.exceptions.Timeout:
        raise LLMError(f"The LLM server at {config.LLM_BASE_URL} took too long to answer.") from None

    if response.status_code != 200:
        raise LLMError(f"The LLM server answered with error {response.status_code}: {response.text[:300]}")

    try:
        return response.json()["choices"][0]["message"]["content"].strip()
    except (ValueError, KeyError, IndexError, TypeError, AttributeError):
        raise LLMError(f"The LLM server sent a reply in an unexpected format: {response.text[:300]}") from None
