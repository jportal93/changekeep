"""Classification of columns with Claude, through the Anthropic SDK."""
import json

import anthropic

MODEL = "claude-opus-5-5"


def classify(prompt, columns, schema, model=None):
    """Sends one batch of column descriptions and returns the parsed answer."""
    client = anthropic.Anthropic()
    try:
        response = client.beta.messages.create(
            model=model or MODEL,
            max_tokens=16000,
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
            system=prompt,
            output_config={"effort": "medium", "format": {"type": "json_schema", "schema": schema}},
            messages=[{"role": "user", "content": json.dumps(columns, ensure_ascii=False)}],
        )
    except anthropic.AuthenticationError as error:
        raise RuntimeError("Claude rejected the credentials. Run `ant auth login` or set ANTHROPIC_API_KEY") from error
    except anthropic.RateLimitError as error:
        raise RuntimeError("Claude rate limit reached, try again later or lower --sample") from error
    except anthropic.APIStatusError as error:
        raise RuntimeError(f"Claude returned an error ({error.status_code}): {error.message}") from error
    except anthropic.APIConnectionError as error:
        raise RuntimeError("Could not reach the Claude API") from error
    if response.stop_reason == "refusal":
        raise RuntimeError("Claude declined to classify this batch")
    if response.stop_reason == "max_tokens":
        raise RuntimeError("The answer was cut short: scan fewer tables at a time")
    text = next(block.text for block in response.content if block.type == "text")
    return json.loads(text)
