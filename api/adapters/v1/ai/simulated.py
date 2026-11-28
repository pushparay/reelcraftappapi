"""
Deterministic, template-based copy so the app works end to end without API keys.
Results are always marked simulated=True and the job records provider="simulated".
"""
import hashlib
import re

from api.adapters.v1.ai.base import AIProvider, CopyContext, CopyOutput, apply_rules

HOOKS = {
    "fun": ["You need this in your life", "Okay, this is a game changer", "Stop scrolling — look at this",
            "Your new favourite thing", "Wait for it…"],
    "professional": ["Built for people who expect more", "Quality you can rely on", "Designed to perform",
                     "The smarter choice", "Meet your new essential"],
    "luxury": ["Quietly exceptional", "Crafted for the few", "Elegance, distilled", "The art of detail",
               "Made to be treasured"],
}
CTAS = {
    "fun": "Tap the link and treat yourself ✨",
    "professional": "Learn more at the link in bio.",
    "luxury": "Discover it now.",
}
BASE_TAGS = {
    "instagram": ["instagood", "shopsmall", "newin", "musthave", "styleinspo", "photooftheday", "trending",
                  "giftideas", "dailyfinds", "explore"],
    "tiktok": ["fyp", "tiktokmademebuyit", "viral", "foryou", "musthave"],
    "youtube": ["shorts", "review", "unboxing", "viral", "trending"],
}


def _words(text):
    return [w for w in re.findall(r"[A-Za-z][A-Za-z0-9]+", text or "") if len(w) > 3][:3]


class SimulatedProvider(AIProvider):
    name = "simulated"
    simulated = True

    def generate_copy(self, ctx: CopyContext):
        seed = int(hashlib.sha256(f"{ctx.title}|{ctx.platform}|{ctx.tone}|{ctx.description[:80]}"
                                  .encode()).hexdigest(), 16)
        tone = ctx.tone if ctx.tone in HOOKS else "fun"
        subject = ctx.title or ctx.brand or ("this clip" if ctx.media_kind == "video" else "this find")
        hook = HOOKS[tone][seed % len(HOOKS[tone])]
        if ctx.title and ctx.platform != "tiktok":
            hook = f"{hook}: {ctx.title}"[:80]
        price = f" Now {ctx.price} {ctx.currency}.".rstrip() if ctx.price else ""
        desc = (ctx.description[:180].rsplit(" ", 1)[0] + "…") if len(ctx.description) > 180 else ctx.description
        if ctx.platform == "tiktok":
            caption = f"{subject} 👀{price} {CTAS[tone]}"
        elif ctx.platform == "youtube":
            caption = f"A quick look at {subject}. {desc or 'Short, sharp and worth a watch.'}{price}"
        else:
            caption = (f"{hook}\n\n{desc or f'Say hello to {subject}.'}{price}\n\n{CTAS[tone]}")
        product_tags = [w.lower() for w in _words(ctx.title)]
        pool = product_tags + BASE_TAGS.get(ctx.platform, BASE_TAGS["instagram"])
        count = max(ctx.rules.hashtags_min, min(ctx.rules.hashtags_max, 5 if ctx.platform != "instagram" else 8))
        output = CopyOutput(
            hook=hook,
            caption=caption.strip(),
            hashtags=pool[:count],
            alt_text=(ctx.image_description or f"{ctx.media_kind.capitalize()} of {subject}.")[:300],
            title=f"{subject} in 60 seconds"[: ctx.rules.title_max_chars or 100] if ctx.platform == "youtube" else "",
        )
        return apply_rules(output, ctx.rules, provider=self.name, simulated=True)
