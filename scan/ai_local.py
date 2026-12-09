"""Classification of columns with a model served by Ollama on this machine or network.

Nothing is sent outside the address in --local-url.
"""
import json
import urllib.error
import urllib.request

MODEL = "qwen2.5"
URL = "http://127.0.0.1:11434"


def classify(prompt, columns, schema, model=None, url=None):
    body = {
        "model": model or MODEL,
        "stream": False,
        "format": schema,
        "options": {"temperature": 0},
        "messages": [
            {"role": "system", "content": prompt},
            {"role": "user", "content": json.dumps(columns, ensure_ascii=False)},
        ],
    }
    request = urllib.request.Request(f"{(url or URL).rstrip('/')}/api/chat", data=json.dumps(body).encode(),
                                     headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=600) as response:
            answer = json.load(response)
    except urllib.error.HTTPError as error:
        raise RuntimeError(f"The local model returned an error ({error.code}): {error.read().decode()[:200]}") from error
    except urllib.error.URLError as error:
        raise RuntimeError(f"Could not reach the local model at {url or URL}: {error.reason}") from error
    return json.loads(answer["message"]["content"])
