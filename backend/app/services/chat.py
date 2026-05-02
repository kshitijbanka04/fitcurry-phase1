"""
Chat service — intent parsing via Claude Haiku with regex fallback.
"""
import os
import re
import json
import logging
from typing import Optional

logger = logging.getLogger(__name__)

USE_HAIKU = bool(os.environ.get('ANTHROPIC_API_KEY'))

if USE_HAIKU:
    try:
        from anthropic import Anthropic
        _anthropic_client = Anthropic()
        logger.info("Haiku intent parser: ENABLED")
    except ImportError:
        USE_HAIKU = False
        _anthropic_client = None
        logger.warning("anthropic package missing — using regex fallback")
else:
    _anthropic_client = None
    logger.info("Haiku intent parser: DISABLED (no ANTHROPIC_API_KEY)")


INTENT_PARSER_PROMPT = '''You are parsing a fashion shopper's request into structured intent.

User message: "{message}"

Extract these fields. Use null when not specified.

- occasion: one of [work, casual, everyday, party, date, wedding-guest, festival, beach, athleisure] or null
- price_max: integer rupees, null if not specified
- aesthetic: list of vibes from [minimalist, classic, luxury, streetwear, edgy, trendy, vintage, romantic, boho, sporty, ethnic-fusion]
- garment_focus: list of garment types if specific (e.g. ["dress","kurta"])
- exclusions: list of things to avoid (e.g. ["florals","red"])
- modesty: list of modesty preferences (e.g. ["modest","covered-arms"])

Available aesthetic vocabulary mappings:
- "clean girl" -> ["minimalist","classic"]
- "y2k" -> ["vintage","trendy","edgy"]
- "old money" -> ["minimalist","classic","luxury"]
- "boho" -> ["boho","romantic"]
- "indo-fusion" -> ["ethnic-fusion","classic"]

Respond ONLY with valid JSON, no other text:
{{"occasion": "...", "price_max": ..., "aesthetic": [...], "garment_focus": [...], "exclusions": [...], "modesty": [...]}}'''


def parse_intent_haiku(message: str) -> dict:
    """Real Claude Haiku call to parse intent."""
    prompt = INTENT_PARSER_PROMPT.format(message=message)
    response = _anthropic_client.messages.create(
        model="claude-haiku-4-5",
        max_tokens=400,
        messages=[{"role": "user", "content": prompt}]
    )
    text = response.content[0].text.strip()
    if '```json' in text:
        text = text.split('```json')[1].split('```')[0]
    elif '```' in text:
        text = text.split('```')[1].split('```')[0]
    return json.loads(text.strip())


def parse_intent_regex(message: str, world_model: dict = None) -> dict:
    """Regex-based fallback parser."""
    intent = {
        'occasion': None,
        'price_max': None,
        'aesthetic': [],
        'garment_focus': [],
        'exclusions': [],
        'modesty': [],
    }
    msg = message.lower()
    
    occasion_keywords = {
        'wedding-guest': ['wedding', 'shaadi', 'sangeet', 'reception', 'mehendi'],
        'work': ['work', 'office', 'meeting'],
        'party': ['party', 'date', 'night out'],
        'festival': ['festival', 'diwali', 'holi'],
        'beach': ['beach', 'vacation', 'trip'],
        'casual': ['casual', 'everyday', 'daily'],
        'athleisure': ['gym', 'workout', 'yoga', 'active'],
    }
    for occ, kws in occasion_keywords.items():
        if any(kw in msg for kw in kws):
            intent['occasion'] = occ
            break
    
    m = re.search(r'under\s*(\d+)k', msg)
    if m:
        intent['price_max'] = int(m.group(1)) * 1000
    else:
        m = re.search(r'under\s*(?:rs\.?|inr|₹)?\s*(\d+)', msg)
        if m:
            intent['price_max'] = int(m.group(1))
    
    if world_model:
        vocab_map = world_model.get('vocabulary_map', {})
        for phrase, mapping in vocab_map.items():
            if phrase.lower() in msg:
                for vibe in mapping.get('vibe', []):
                    if vibe not in intent['aesthetic']:
                        intent['aesthetic'].append(vibe)
    
    for vibe in ['minimalist', 'classic', 'boho', 'sporty', 'romantic',
                'streetwear', 'vintage', 'luxury', 'edgy', 'trendy', 'ethnic-fusion']:
        if vibe in msg and vibe not in intent['aesthetic']:
            intent['aesthetic'].append(vibe)
    
    for g in ['dress', 'kurta', 'saree', 'lehenga', 'jeans', 'blazer',
              'top', 'skirt', 'jacket', 'shirt', 'trouser']:
        if g in msg:
            intent['garment_focus'].append(g)
    
    if 'no floral' in msg or 'not floral' in msg or 'without floral' in msg:
        intent['exclusions'].append('florals')
    
    if 'modest' in msg or 'covered' in msg or 'sleeves' in msg:
        intent['modesty'].append('modest')
    
    return intent


def parse_intent(message: str, world_model: dict = None) -> dict:
    """Main entry point. Tries Haiku, falls back to regex."""
    if USE_HAIKU and _anthropic_client:
        try:
            return parse_intent_haiku(message)
        except Exception as e:
            logger.warning(f"Haiku failed ({e}), falling back to regex")
            return parse_intent_regex(message, world_model)
    return parse_intent_regex(message, world_model)


def generate_assistant_message(intent: dict, top_outfit: Optional[dict]) -> str:
    """Generate a natural reply to show in chat. Simple template-based for V1."""
    parts = []
    
    if intent.get('occasion'):
        parts.append(f"for {intent['occasion'].replace('-', ' ')}")
    if intent.get('aesthetic'):
        parts.append(f"with a {' / '.join(intent['aesthetic'])} feel")
    if intent.get('price_max'):
        parts.append(f"under ₹{intent['price_max']}")
    if intent.get('exclusions'):
        parts.append(f"without {' or '.join(intent['exclusions'])}")
    
    framing = "Looking " + ", ".join(parts) if parts else "Looking around"
    
    if top_outfit:
        return f"{framing}. Here's an outfit I think you'll like — tap to see more like it."
    else:
        return f"{framing}. Couldn't find a strong match — let me know if you'd like to adjust the brief."
