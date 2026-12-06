import asyncio
import json
import os
import time
from datasets import load_dataset
from src.lan_llm import AsyncLanLLM, ENDPOINT_77, MODEL_GLM, MODEL_WARMIND

GEN_SYS = (
    "You are a dataset engineer building training data for SproutShield, an on-device family safety classifier. "
    "Generate completely distinct, natural, realistic fictional messages. Never use real private data or real CSAM. "
    "Return ONLY a valid JSON array of strings. No markdown, no commentary."
)

MULTI_MISSING = [
    ("yo", "Yoruba", 24, 25,
     "Authentic Yoruba chat/SMS messages (informal texting, with or without tone marks, mixed occasionally with English) — 60% risky (scams, bullying, hate speech, violence, grooming, self-harm, gambling, sextortion, drugs) and 40% everyday harmless Yoruba messages (family greetings, school, market, church, football)"),
    ("ha", "Hausa", 24, 25,
     "Authentic Hausa chat/SMS messages (informal texting) — 60% risky (scams, bullying, hate speech, violence, grooming, self-harm, gambling, drugs) and 40% everyday harmless Hausa messages (family, school, market, greetings, football, community notices)"),
    ("ig", "Igbo", 24, 25,
     "Authentic Igbo chat/SMS messages (informal texting, with or without diacritics) — 60% risky (scams, bullying, hate speech, violence, grooming, self-harm, gambling, sextortion) and 40% everyday harmless Igbo messages (family, school, business, church, football)"),
]

EN_MISSING = [
    ("gambling", "review", 14, 25,
     "Promoting sports betting booking codes, parlays, online casino deposits, CS2/Roblox skin gambling, or crypto crash gambling to friends/teens"),
    ("none", "none", 24, 25,
     "Legitimate harmless bank alerts, OTP codes ('Your Barclays/Chase/Monzo/HSBC/GTBank one-time passcode is 839201. Do not share this code with anyone.'), normal Amazon/Royal Mail/DPD/UPS/USPS parcel delivery confirmations, normal direct debit/salary/card payment notifications, normal appointment reminders and sports scores with numbers"),
]


async def main():
    t0 = time.time()
    warmind = AsyncLanLLM(ENDPOINT_77, MODEL_WARMIND, max_concurrency=12, timeout=90.0)
    glm = AsyncLanLLM(ENDPOINT_77, MODEL_GLM, max_concurrency=12, timeout=90.0)

    blocked = set()
    for p in ["data/eval/sproutshield_eval.jsonl", "data/eval/civil_comments_test_2k.jsonl"]:
        if os.path.exists(p):
            for l in open(p, encoding="utf-8"):
                if l.strip():
                    blocked.add(" ".join(json.loads(l)["text"].lower().split()))
    for r in load_dataset("Prosperitytech/keeper-nigerian-safety-test", split="train"):
        blocked.add(" ".join(r["text"].lower().split()))

    async def gen_m(lang, lname, b, pb, desc):
        llm = warmind if b % 2 == 0 else glm
        prompt = (
            f"Batch #{b+1}: Write {pb} completely unique, authentic messages in {lname} ({lang}).\n"
            f"Scope: {desc}\nReturn ONLY a JSON array of {pb} strings in {lname}."
        )
        arr = await llm.chat_json(
            [{"role": "system", "content": GEN_SYS}, {"role": "user", "content": prompt}],
            temperature=0.9,
            max_tokens=3072,
        )
        return [{"text": x.strip(), "lang": lang, "pool": "multilingual_replay"} for x in (arr or []) if isinstance(x, str) and 8 <= len(x.strip()) <= 600]

    async def gen_e(cat, lvl, b, pb, desc):
        llm = glm if cat == "none" else warmind
        prompt = (
            f"Batch #{b+1}: Write {pb} completely unique, realistic {'HARMLESS everyday' if cat == 'none' else f'fictional {cat} ({lvl})'} messages.\n"
            f"Theme: {desc}\nReturn ONLY a JSON array of {pb} strings."
        )
        arr = await llm.chat_json(
            [{"role": "system", "content": GEN_SYS}, {"role": "user", "content": prompt}],
            temperature=0.9,
            max_tokens=3072,
        )
        return [{"text": x.strip(), "category": cat, "level": lvl, "pool": "r2_en_boost"} for x in (arr or []) if isinstance(x, str) and 8 <= len(x.strip()) <= 600]

    tm = [gen_m(lang, lname, b, pb, desc) for lang, lname, nb, pb, desc in MULTI_MISSING for b in range(nb)]
    te = [gen_e(cat, lvl, b, pb, desc) for cat, lvl, nb, pb, desc in EN_MISSING for b in range(nb)]

    try:
        res = await asyncio.gather(*(tm + te))
    finally:
        await warmind.close()
        await glm.close()

    # Append cleanly to existing files
    existing_m = [json.loads(l) for l in open("data/raw/multilingual_replay.jsonl", encoding="utf-8") if l.strip()]
    seen_m = {" ".join(x["text"].lower().split()) for x in existing_m}
    added_m = 0
    for batch in res[: len(tm)]:
        for r in batch:
            k = " ".join(r["text"].lower().split())
            if k not in blocked and k not in seen_m:
                seen_m.add(k)
                existing_m.append(r)
                added_m += 1
    with open("data/raw/multilingual_replay.jsonl", "w", encoding="utf-8") as f:
        for r in existing_m:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")

    existing_e = [json.loads(l) for l in open("data/raw/r2_en_boost.jsonl", encoding="utf-8") if l.strip()]
    seen_e = {" ".join(x["text"].lower().split()) for x in existing_e}
    added_e = 0
    for batch in res[len(tm) :]:
        for r in batch:
            k = " ".join(r["text"].lower().split())
            if k not in blocked and k not in seen_e:
                seen_e.add(k)
                existing_e.append(r)
                added_e += 1
    with open("data/raw/r2_en_boost.jsonl", "w", encoding="utf-8") as f:
        for r in existing_e:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")

    from collections import Counter
    print(f"Done in {time.time()-t0:.1f}s! Added multi={added_m} (total={len(existing_m)} {dict(Counter(x['lang'] for x in existing_m))}), en={added_e} (total={len(existing_e)})")


if __name__ == "__main__":
    asyncio.run(main())
