"""
vision/vision_agent.py — Chef AI v5.0
Claude Vision API for fridge/pantry photo analysis.
Auto-detects ingredients with expiry risk scoring.
"""

import base64
import json
import re
import os
import io
from typing import List, Dict, Any, Optional, Tuple
from PIL import Image


def analyse_food_image_anthropic(image_bytes: bytes, image_media_type: str = "image/jpeg",
                                  context: str = "fridge") -> Dict[str, Any]:
    """Analyse food image using Claude Vision with expiry risk."""
    try:
        import anthropic
        client = anthropic.Anthropic(api_key=os.getenv("ANTHROPIC_API_KEY", ""))
        img_b64 = base64.standard_b64encode(image_bytes).decode("utf-8")

        response = client.messages.create(
            model="claude-sonnet-4-20250514",
            max_tokens=1500,
            messages=[{
                "role": "user",
                "content": [
                    {"type": "image", "source": {"type": "base64", "media_type": image_media_type, "data": img_b64}},
                    {"type": "text", "text": f"""Expert kitchen AI analysing a {context} image.
Identify ALL visible food items with expiry risk assessment.

Return ONLY valid JSON:
{{
    "detected_items": [
        {{
            "name": "item name (lowercase)",
            "quantity": "estimated number",
            "unit": "pieces/kg/grams/liters/bunch",
            "freshness": "fresh/good/use-soon/expiring",
            "expiry_risk": 0.0,
            "category": "vegetables/fruits/dairy/proteins/grains/condiments/beverages/other",
            "visual_cues": "what you see that indicates freshness"
        }}
    ],
    "scene_description": "one sentence",
    "suggested_recipes": ["recipe1", "recipe2", "recipe3"],
    "expiring_concerns": ["item that needs attention"],
    "fridge_organization_tip": "one tip for better storage",
    "confidence": 0.95
}}

Expiry risk: 0.0=very fresh, 0.5=use this week, 1.0=use today or discard
Return ONLY the JSON, no explanation."""}
                ]
            }]
        )
        raw = response.content[0].text.strip()
        raw = re.sub(r"```[a-z]*", "", raw).replace("```", "").strip()
        result = json.loads(raw)
        result["model_used"] = "claude-sonnet-4-20250514"
        return result
    except Exception as e:
        return {"detected_items": [], "scene_description": f"Vision error: {e}",
                "suggested_recipes": [], "expiring_concerns": [], "confidence": 0.0}


def analyse_food_image_groq(image_bytes: bytes, client, context: str = "fridge") -> Dict[str, Any]:
    """Fallback: Groq LLaMA Vision."""
    try:
        img_b64 = base64.b64encode(image_bytes).decode("utf-8")
        mime = "image/jpeg"
        if image_bytes[:8] == b'\x89PNG\r\n\x1a\n':
            mime = "image/png"
        elif image_bytes[:4] == b'RIFF':
            mime = "image/webp"

        response = client.chat.completions.create(
            model="llama-4-scout-17b-16e-instruct",
            messages=[{
                "role": "user",
                "content": [
                    {"type": "image_url", "image_url": {"url": f"data:{mime};base64,{img_b64}"}},
                    {"type": "text", "text": f"""Analyse this {context} image. Return ONLY JSON:
{{"detected_items":[{{"name":"item","quantity":"amount","unit":"unit","freshness":"fresh/good/use-soon","expiry_risk":0.2,"category":"type"}}],"scene_description":"brief","suggested_recipes":["r1","r2"],"expiring_concerns":[],"confidence":0.85}}"""}
                ]
            }],
            max_tokens=1000, temperature=0.1,
        )
        raw = response.choices[0].message.content.strip()
        raw = re.sub(r"```[a-z]*", "", raw).replace("```", "").strip()
        result = json.loads(raw)
        result["model_used"] = "llama-vision"
        return result
    except Exception as e:
        return {"detected_items": [], "scene_description": f"Groq vision error: {e}",
                "suggested_recipes": [], "expiring_concerns": [], "confidence": 0.0}


def analyse_food_image(image_bytes: bytes, groq_client=None, context: str = "fridge") -> Dict[str, Any]:
    """Smart dispatcher: Claude first, Groq fallback."""
    if os.getenv("ANTHROPIC_API_KEY"):
        result = analyse_food_image_anthropic(image_bytes, context=context)
        if result.get("confidence", 0) > 0:
            return result
    if groq_client:
        return analyse_food_image_groq(image_bytes, groq_client, context)
    return {"detected_items": [], "scene_description": "No vision model available.",
            "suggested_recipes": [], "expiring_concerns": [], "confidence": 0.0, "model_used": "none"}


def image_to_inventory(image_bytes: bytes, db, groq_client=None, context: str = "fridge") -> Tuple[Dict, str]:
    """Full pipeline: photo → detect → inventory → summary."""
    result = analyse_food_image(image_bytes, groq_client, context)

    if not result["detected_items"]:
        return result, "⚠️ No items detected. Try a clearer, better-lit photo."

    days_map = {"fresh": 7, "good": 5, "use-soon": 2, "expiring": 1}
    added, failed = [], []

    for item in result["detected_items"]:
        name = item.get("name", "").lower().strip()
        if not name:
            continue
        try:
            qty = float(str(item.get("quantity", "1")))
        except ValueError:
            qty = 1.0
        category = item.get("category", "other")
        freshness = item.get("freshness", "good")
        is_peri = category in ("vegetables", "fruits", "dairy", "proteins")
        try:
            success = db.add_grocery(
                item_name=name, quantity=qty, unit=item.get("unit", "pieces"),
                category=category, is_perishable=is_peri,
                days_until_expiry=days_map.get(freshness, 5) if is_peri else None
            )
            (added if success else failed).append(name)
        except Exception:
            failed.append(name)

    model = result.get("model_used", "AI")
    confidence_pct = result.get("confidence", 0) * 100

    lines = [
        f"📸 **Detected {len(result['detected_items'])} items** via {model} (confidence: {confidence_pct:.0f}%)",
        f"🔍 *{result['scene_description']}*",
        "",
    ]

    if added:
        # Sort by expiry risk
        expiry_items = [(i, i.get("expiry_risk", 0)) for i in result["detected_items"]
                        if i.get("name", "").lower() in added]
        expiry_items.sort(key=lambda x: x[1], reverse=True)

        lines.append("✅ **Added to pantry:**")
        for item, risk in expiry_items[:8]:
            badge = "🔴" if risk > 0.7 else "🟡" if risk > 0.3 else "🟢"
            lines.append(f"  {badge} {item['name'].title()} — {item.get('quantity', '?')} {item.get('unit', '')}")

    if result.get("expiring_concerns"):
        lines.append("\n⚠️ **Use soon:**")
        for e in result["expiring_concerns"]:
            lines.append(f"  🔴 {e}")

    if result.get("fridge_organization_tip"):
        lines.append(f"\n💡 **Storage tip:** {result['fridge_organization_tip']}")

    if result.get("suggested_recipes"):
        lines.append("\n🍳 **You could make:**")
        for r in result["suggested_recipes"][:3]:
            lines.append(f"  • {r}")

    return result, "\n".join(lines)


def preprocess_image(image_bytes: bytes, max_size: int = 1568) -> Tuple[bytes, str]:
    """Resize to Claude's max supported size."""
    try:
        img = Image.open(io.BytesIO(image_bytes))
        if img.mode in ("RGBA", "P"):
            img = img.convert("RGB")
        w, h = img.size
        if max(w, h) > max_size:
            ratio = max_size / max(w, h)
            img = img.resize((int(w * ratio), int(h * ratio)), Image.LANCZOS)
        buf = io.BytesIO()
        img.save(buf, format="JPEG", quality=85, optimize=True)
        return buf.getvalue(), "image/jpeg"
    except Exception:
        return image_bytes, "image/jpeg"


def render_image_input_ui(db, groq_client=None) -> Optional[str]:
    """Streamlit UI for fridge photo → auto inventory."""
    import streamlit as st

    st.markdown("**📸 Photo Input** — Photograph your fridge or ingredients")

    img_file = st.file_uploader(
        "Upload food photo", type=["jpg", "jpeg", "png", "webp"],
        key="food_image_upload", label_visibility="collapsed"
    )

    if img_file:
        col1, col2 = st.columns([1, 1])
        with col1:
            st.image(img_file, caption="Your photo", use_container_width=True)
        with col2:
            context = st.selectbox(
                "What is this?",
                ["fridge", "pantry shelf", "ingredients on counter", "grocery bag", "cooked dish"],
                key="img_context"
            )
            anthropic_key = os.getenv("ANTHROPIC_API_KEY", "")
            if anthropic_key:
                st.success("✅ Claude Vision ready")
            else:
                st.warning("⚠️ Set ANTHROPIC_API_KEY for best results")

            if st.button("🔍 Analyse & Add to Pantry", use_container_width=True, type="primary"):
                raw_bytes = img_file.read()
                img_bytes, _ = preprocess_image(raw_bytes)
                with st.spinner("🤖 Analysing with AI Vision…"):
                    result, summary = image_to_inventory(img_bytes, db, groq_client, context)
                st.markdown(summary)
                st.session_state["last_vision_result"] = result
                return summary
    return None