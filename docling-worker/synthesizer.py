import re
import requests

LLM_URL = "http://llm:8080/v1/chat/completions"

# Matches markdown image syntax with embedded base64 data URIs
_BASE64_IMAGE_PATTERN = re.compile(r'!\[([^\]]*)\]\(data:image/[^;]+;base64,[^\)]+\)')

# Rough safety cap: ~4 chars/token, leave room for prompt wrapper + 512 max_tokens response,
# within a 4096 context window
MAX_DOC_CHARS = 10000


def strip_base64_images(markdown_text: str) -> str:
    """Replace embedded base64 image data URIs with a lightweight placeholder
    before sending to the LLM. Images aren't needed for text summarization,
    and they can blow up token count by orders of magnitude."""
    return _BASE64_IMAGE_PATTERN.sub(r'[Image: \1]', markdown_text)


def synthesize(markdown_text: str) -> str:
    """
    Send markdown text to local llama.cpp server and get a synthesized summary.
    """
    clean_text = strip_base64_images(markdown_text)

    if len(clean_text) > MAX_DOC_CHARS:
        clean_text = clean_text[:MAX_DOC_CHARS] + "\n\n[... document truncated for summarization ...]"

    prompt = f"""You are given the content of a document below. Write a concise summary highlighting the main points.

Document:
{clean_text}

Summary:"""

    payload = {
        "messages": [
            {"role": "user", "content": prompt}
        ],
        "temperature": 0.3,
        "max_tokens": 512
    }

    response = requests.post(LLM_URL, json=payload)
    response.raise_for_status()
    data = response.json()
    return data["choices"][0]["message"]["content"]


# Quick test when run directly
if __name__ == "__main__":
    with open("output.md", "r", encoding="utf-8") as f:
        text = f.read()

    result = synthesize(text)
    print("📝 Synthesis result:\n")
    print(result)