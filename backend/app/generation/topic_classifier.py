"""
LLM-based topic classifier for dynamic academic subject detection
Uses the same Google GenAI SDK as llm_client.py
"""
import logging
from typing import Dict, Optional
from google import genai
from google.genai import types as genai_types

from app.core.prompts import Prompts, ResolvedPrompt
from app.core.tracing import UsageSink, record_usage
from app.generation.prompt_specs import REPO_PROMPTS, TOPIC_CLASSIFIER, topic_prompt

logger = logging.getLogger("rag_assistant")

# The call had no limit until Day 29; a slow Gemini once held a chat for 46 s (Day 25).
TOPIC_TIMEOUT_SECONDS = 10

class TopicClassifier:
    def __init__(self, client: genai.Client, model_name: str, prompts: Prompts = REPO_PROMPTS) -> None:
        self.client = client
        self.model_name = model_name
        self.prompts = prompts

    def prompt(self) -> ResolvedPrompt:
        """The managed `topic-classifier` version to use (Day 25); resolve it before the span opens so the
        span can link it."""
        return self.prompts.get(TOPIC_CLASSIFIER)

    def classify_topic(self, text: str, usage: Optional[UsageSink] = None, prompt: Optional[ResolvedPrompt] = None) -> Dict:
        """
        Extract the primary academic subject/topic from user query

        Args:
            text: User query text
            usage: receives the call's token counts (Day 24); stays None if the call failed
            prompt: the managed prompt version (Day 25); None = resolve it now

        Returns:
            dict with 'topic', 'confidence', and 'method' keys
        """
        
        prompt_text = topic_prompt(prompt or self.prompt(), text)

        try:
            response = self.client.models.generate_content(
                model=self.model_name,
                contents=prompt_text,
                config=genai_types.GenerateContentConfig(
                    http_options=genai_types.HttpOptions(timeout=TOPIC_TIMEOUT_SECONDS * 1000),
                ),
            )
            record_usage("topic_tagging", self.model_name, response, usage)

            # Extract text from response
            topic = response.text.strip() if hasattr(response, 'text') else str(response).strip()
            
            # Clean up the response
            topic = topic.replace('"', '').replace("'", "").replace('*', '').strip()
            
            # Remove common prefixes
            topic = topic.replace('Topic:', '').replace('Subject:', '').strip()
            
            # Validation
            if len(topic.split()) > 5 or len(topic) > 50 or not topic:
                topic = "General"
            
            # High confidence since LLM understands context well
            confidence = 0.85 if topic != "General" else 0.0
            
            logger.info(f"Topic extracted: '{topic}' from query: '{text[:50]}...'")
            
            return {
                'topic': topic,
                'confidence': confidence,
                'method': 'llm_extraction'
            }
            
        except Exception as e:
            logger.error(f"Topic extraction failed: {e}")
            return {
                'topic': 'General',
                'confidence': 0.0,
                'method': 'error_fallback'
            }
