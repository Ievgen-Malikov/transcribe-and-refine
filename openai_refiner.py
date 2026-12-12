"""
Utilities for cleaning up transcripts with the OpenAI API.
"""

import argparse
import hashlib
import logging
import os
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

from dotenv import load_dotenv
from openai import OpenAI

from runtime_check import require_python_310

require_python_310()

logger = logging.getLogger(__name__)

# Load environment variables from .env when available.
load_dotenv()


class TextRefiner:
    """Refine raw speech-to-text output with OpenAI."""

    def __init__(self, api_key: str = None, model: str = None):
        """
        Initialize the OpenAI client.

        Args:
            api_key: OpenAI API key. Falls back to OPENAI_API_KEY from .env.
            model: Model name. Falls back to OPENAI_MODEL from .env.
        """
        if api_key is None:
            api_key = os.getenv('OPENAI_API_KEY')
            if not api_key:
                raise ValueError("OpenAI API key was not found. Create a .env file and set OPENAI_API_KEY.")

        self.client = OpenAI(api_key=api_key, max_retries=0)

        if model is None:
            model = os.getenv('OPENAI_MODEL', 'gpt-4o')
        self.model = model

        logger.info("Initialized TextRefiner with model %s", self.model)

    def refine_text(self, text: str, custom_prompt: str = None) -> str:
        """
        Clean up a transcript using the configured model.

        Args:
            text: Input transcript to refine
            custom_prompt: Optional custom system prompt

        Returns:
            Refined transcript text
        """
        if not text or not text.strip():
            logger.warning("Received an empty transcript to refine")
            return ""

        instructions = custom_prompt or self._create_default_prompt()
        logger.info("Sending %s characters to %s for refinement", len(text), self.model)

        if self.model.startswith('gpt-6'):
            response = self.client.responses.create(
                model=self.model,
                instructions=instructions,
                input=text,
                store=False,
            )
            if response.status != 'completed':
                raise ValueError("The model did not finish editing the transcript.")
            refined = response.output_text
        else:
            # Keep older models and custom Chat Completions endpoints usable.
            response = self.client.chat.completions.create(
                model=self.model,
                messages=[
                    {"role": "system", "content": instructions},
                    {"role": "user", "content": text},
                ],
            )
            choice = response.choices[0]
            if choice.finish_reason != 'stop':
                raise ValueError("The model did not finish editing the transcript.")
            refined = choice.message.content

        if not refined or not refined.strip():
            raise ValueError("The model returned no edited text.")
        return refined.strip()

    def _create_default_prompt(self) -> str:
        """
        Build the default system prompt for generic transcript cleanup.

        Returns:
            System prompt text
        """
        return """You are a professional transcript editor.

You will receive speech-to-text output that was generated from an audio recording.

Your task:
1. Remove obvious filler words, repeated fragments, and transcription artifacts when they do not add meaning.
2. Keep the original meaning, tone, and language of the source content.
3. Fix only obvious recognition mistakes that are clearly implied by the surrounding context.
4. Do not invent new facts, sentences, or structure that is not supported by the source transcript.
5. Return only the cleaned transcript without explanations, notes, or markdown.
"""

    def refine_transcript(self, text: str) -> str:
        """
        Refine a raw transcript with the default cleanup prompt.

        Args:
            text: Raw transcript text

        Returns:
            Cleaned transcript
        """
        return self.refine_text(text)

    def refine_fairy_tale(self, text: str) -> str:
        """Backward-compatible alias for older code paths."""
        return self.refine_transcript(text)


def refine_transcribed_text(text: str, api_key: str = None, model: str = None) -> str:
    """
    Convenience helper for refining a transcript.

    Args:
        text: Transcript text
        api_key: Optional OpenAI API key
        model: Optional model name

    Returns:
        Cleaned transcript
    """
    refiner = TextRefiner(api_key=api_key, model=model)
    return refiner.refine_text(text)


def main(argv=None) -> int:
    """Edit a transcript file and write a sibling file with its original stem."""
    parser = argparse.ArgumentParser(description="Edit a transcript using OpenAI.")
    parser.add_argument("transcript", type=Path, help="UTF-8 transcript file")
    args = parser.parse_args(argv)
    source = args.transcript
    stem = source.stem.encode('utf-8')
    suffix = '_refined.txt'
    if len(stem) + len(suffix) > 255:
        # Leave room for the suffix without merging inputs that share a long prefix.
        suffix = '-' + hashlib.sha256(source.name.encode('utf-8')).hexdigest()[:12] + suffix
        stem = stem[: 255 - len(suffix)]
    output = source.with_name(stem.decode('utf-8', errors='ignore') + suffix)
    try:
        raw = source.read_text(encoding="utf-8")
        if output.is_dir():
            raise IsADirectoryError(f"Output path is a directory: {output.name}")
        with TemporaryDirectory(dir=source.parent) as staging:
            temporary = Path(staging, 'edited.txt')
            with temporary.open('w', encoding='utf-8') as destination:
                destination.write(refine_transcribed_text(raw))
            temporary.replace(output)
    except Exception as error:
        print(f"Could not edit {source.name}: {error}", file=sys.stderr)
        return 1

    print(f"Saved edited transcript to {output}")
    return 0


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    raise SystemExit(main())
