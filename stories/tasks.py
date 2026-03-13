"""
Celery tasks for chapter generation.
"""
import json
import re
import logging

import requests
from celery import shared_task
from django.conf import settings

from .models import Story, Chapter

logger = logging.getLogger(__name__)

# Fallback choices when JSON parsing fails
FALLBACK_CHOICES = ['Continue', 'Go back', 'Change approach']

OLLAMA_URL = f"{settings.OLLAMA_BASE_URL.rstrip('/')}/api/generate"
OLLAMA_MODEL = settings.OLLAMA_MODEL

SYSTEM_PROMPT = "Output only story text. Same language as topic. No JSON."

USER_PROMPT_TEMPLATE = """### Story Topic: {topic}
{prev_choice_block}
### Story Output:"""


def _trim_incomplete_ending(text: str) -> str:
    """Remove cut-off trailing fragment so text ends at a complete sentence or word."""
    if not text or len(text) < 10:
        return text
    s = text.rstrip()
    if s.endswith(('.', '!', '?')):
        return s
    # Find last complete sentence
    for sep in '.!?':
        idx = s.rfind(sep)
        if idx > 0:
            return s[: idx + 1].strip()
    # No sentence end: remove trailing incomplete fragment (e.g. "and had", "help i")
    words = s.split()
    while len(words) > 1:
        last = words[-1]
        if len(last) <= 3 or not last[-1].isalnum():
            words.pop()
        else:
            break
    return ' '.join(words).rstrip(' ,;:')


def _clean_content(text: str) -> str:
    """Remove JSON artifacts, brackets, keys, and prompt phrases from content."""
    if not text or not isinstance(text, str):
        return ""
    s = text.strip()
    # Remove prompt phrase parasites (model sometimes echoes these)
    for phrase in (
        r'Story topic:',
        r'Previous choice:',
        r'### Story Topic:',
        r'### Previous Choice:',
        r'### Story Output:',
        r'Write 1-2 sentences',
        r'Plain text only',
        r'no JSON',
    ):
        s = re.sub(re.escape(phrase), '', s, flags=re.IGNORECASE)
    # Remove common JSON key patterns
    s = re.sub(r'"content"\s*:\s*', '', s, flags=re.IGNORECASE)
    s = re.sub(r'"choices"\s*:\s*\[.*?\]', '', s, flags=re.DOTALL | re.IGNORECASE)
    s = re.sub(r'content\s*:\s*', '', s, flags=re.IGNORECASE)
    s = re.sub(r'choices\s*:\s*\[.*?\]', '', s, flags=re.DOTALL | re.IGNORECASE)
    # Remove stray brackets and quotes
    s = s.replace('{', '').replace('}', '').replace('[', '').replace(']', '')
    s = re.sub(r'^["\']+|["\']+$', '', s)
    s = re.sub(r'\s+', ' ', s).strip()
    s = _trim_incomplete_ending(s)
    return s


def _extract_content_and_choices_from_text(text: str) -> tuple[str, list[str]]:
    """Extract content/choices via regex when JSON is malformed."""
    content = ""
    choices = FALLBACK_CHOICES.copy()
    # "content": "..." or "content":"..."
    content_match = re.search(r'"content"\s*:\s*"((?:[^"\\]|\\.)*)"', text)
    if content_match:
        try:
            content = content_match.group(1).encode().decode('unicode_escape')
        except (ValueError, UnicodeDecodeError):
            content = content_match.group(1).replace('\\n', '\n').replace('\\"', '"')
    # "choices": ["a", "b", "c"]
    choices_match = re.search(r'"choices"\s*:\s*\[(.*?)\]', text, re.DOTALL)
    if choices_match:
        inner = choices_match.group(1)
        items = re.findall(r'"((?:[^"\\]|\\.)*)"', inner)
        if len(items) >= 2:
            out = []
            for item in items[:3]:
                try:
                    out.append(item.encode().decode('unicode_escape')[:80])
                except (ValueError, UnicodeDecodeError):
                    out.append(item.replace('\\n', ' ').replace('\\"', '"')[:80])
            if out:
                choices = out
    return content, choices


def _extract_json_from_text(text: str) -> dict | None:
    """
    Extract JSON from text. Handles markdown blocks, raw {...}, malformed output.
    """
    if not text or not text.strip():
        return None

    cleaned = text.strip()

    # 1. Try full text as JSON
    try:
        data = json.loads(cleaned)
        if isinstance(data, dict):
            return data
    except json.JSONDecodeError:
        pass

    # 2. Markdown ```json ... ```
    code_block = re.search(r'```(?:json)?\s*(\{[\s\S]*?\})\s*```', cleaned)
    if code_block:
        try:
            data = json.loads(code_block.group(1))
            if isinstance(data, dict):
                return data
        except json.JSONDecodeError:
            pass

    # 3. Balanced braces
    start = cleaned.find('{')
    while start != -1:
        depth = 0
        for i, c in enumerate(cleaned[start:], start):
            if c == '{':
                depth += 1
            elif c == '}':
                depth -= 1
                if depth == 0:
                    try:
                        data = json.loads(cleaned[start : i + 1])
                        if isinstance(data, dict):
                            return data
                    except json.JSONDecodeError:
                        pass
                    break
        start = cleaned.find('{', start + 1)

    return None


def _build_user_prompt(topic: str, prev_choice: str | None) -> str:
    prev_choice_block = f"### Previous Choice: {prev_choice}" if prev_choice else ""
    return USER_PROMPT_TEMPLATE.format(
        topic=topic,
        prev_choice_block=prev_choice_block,
    ).strip()


def _parse_ollama_response(raw_text: str) -> tuple[str, list[str]]:
    """
    Parse Ollama response. Plain text mode: content from raw text, choices from fallback.
    Fallback: try JSON/regex if model returned JSON anyway.
    """
    raw = (raw_text or "").strip()
    content = ""
    choices = FALLBACK_CHOICES.copy()

    parsed = _extract_json_from_text(raw)
    if parsed:
        content = str(parsed.get('content', '')).strip()
        raw_choices = parsed.get('choices', [])
        if isinstance(raw_choices, list) and len(raw_choices) >= 2:
            choices = [str(c)[:100] for c in raw_choices[:3]]
    else:
        content, choices = _extract_content_and_choices_from_text(raw)
    if not content and raw:
        content = raw[:500]

    content = _clean_content(content)
    if not content:
        content = "(Failed to generate text. Please try again.)"

    return content, choices


@shared_task(bind=True, max_retries=3)
def generate_chapter(
    self, story_id: int, chapter_number: int, prev_choice: str | None = None
) -> None:
    """Generate chapter via Ollama, save to Chapter, update status."""
    try:
        story = Story.objects.get(pk=story_id)
    except Story.DoesNotExist:
        logger.error(f"Story {story_id} not found")
        return

    chapter, _ = Chapter.objects.get_or_create(
        story=story,
        chapter_number=chapter_number,
        defaults={'status': Chapter.Status.PENDING},
    )

    if chapter.status == Chapter.Status.DONE:
        logger.info(f"Chapter {story_id}/{chapter_number} already done")
        return

    try:
        payload = {
            "model": OLLAMA_MODEL,
            "system": SYSTEM_PROMPT,
            "prompt": _build_user_prompt(story.title, prev_choice),
            "stream": False,
            "options": {"num_predict": 512, "num_ctx": 2048},
        }
        resp = requests.post(OLLAMA_URL, json=payload, timeout=90)
        resp.raise_for_status()
        data = resp.json()
        raw_text = data.get("response", "") or ""
    except requests.RequestException as e:
        logger.exception(f"Ollama request failed: {e}")
        chapter.status = Chapter.Status.FAILED
        chapter.save(update_fields=['status'])
        raise self.retry(exc=e)

    content, choices = _parse_ollama_response(raw_text)

    chapter.content = content
    chapter.choices = choices
    chapter.status = Chapter.Status.DONE
    chapter.save(update_fields=['content', 'choices', 'status'])

    logger.info(f"Chapter {story_id}/{chapter_number} generated successfully")
