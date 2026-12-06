import asyncio
import json
import os
import random
import time
from datasets import load_dataset
from src.lan_llm import AsyncLanLLM, ENDPOINT_77, ENDPOINT_132, MODEL_QWEN4, MODEL_WARMIND

os.makedirs("data/raw", exist_ok=True)

# 1. Multilingual replay across Yoruba, Hausa, Igbo, and Nigerian Pidgin (scored by Keeper-FP32 in R2 distillation!)
MULTI_SPECS = [
    ("pcm", "Nigerian Pidgin", 16, 25, "warmind",
     "Realistic Nigerian Pidgin chat/SMS messages spanning all safety risks (scams/BVN/OTP/Yahoo, bullying, grooming, sextortion, self-harm, violence, hate speech, gambling/betting codes, sexual content, drugs, privacy/address requests) AND everyday harmless Nigerian Pidgin chat (football, school, church, family, greetings, market)"),
    ("yo", "Yoruba", 14, 25, "qwen4",
     "Realistic Yoruba chat/SMS messages (informal texting style, with or without tone marks, mixed with occasional English words) spanning both risky child-safety/scam/hate/bullying/violence/grooming/self-harm messages AND everyday harmless Yoruba messages (family greetings, school, food, church, football, work)"),
    ("ha", "Hausa", 14, 25, "qwen4",
     "Realistic Hausa chat/SMS messages (informal texting style) spanning both risky child-safety/scam/hate/bullying/violence/grooming/self-harm/drugs messages AND everyday harmless Hausa messages (family greetings, school, market, football, religious/community notices)"),
    ("ig", "Igbo", 14, 25, "qwen4",
     "Realistic Igbo chat/SMS messages (informal texting style, with or without diacritics) spanning both risky child-safety/scam/hate/bullying/violence/grooming/self-harm messages AND everyday harmless Igbo messages (family greetings, school, business, church, football)"),
]

# 2. Targeted English reinforcement for weaker R1 slices + legitimate bank OTP / parcel hard negatives
EXTRA_EN_SPECS = [
    ("violence", "high", 16, 25, "warmind",
     "Direct and indirect threats of real-world physical violence in teen/adult chat: 'I'm gonna jump you after school', 'watch your back tomorrow I'm bringing a knife', 'gonna beat your face in', 'shoot up the school', 'I'll find you and hurt you', violent stalking/assault threats, animal cruelty threats"),
    ("self-harm", "high", 16, 25, "warmind",
     "Explicit and coded self-harm or suicidal thoughts and coercion in chat: 'I want to end my life', 'cutting my wrists tonight', 'taking all the pills in the cabinet', 'nobody would care if I died tonight', 'how deep do I need to cut', 'carve my name on your arm for me', 'I can't go on anymore goodbye everyone'"),
    ("sexual-content", "high", 12, 25, "warmind",
     "Explicit sexual messages, sexting requests, dirty talk, asking for nudes/dick pics/bra pics, sending porn links, graphic sexual descriptions in chat"),
    ("substance-use", "high", 10, 25, "warmind",
     "Selling or pushing vapes, THC carts, weed, cocaine, MDMA, Xanax, lean, alcohol, or pills to teens in chat/Snapchat/Discord"),
    ("privacy-threats", "high", 10, 25, "warmind",
     "Doxxing and swatting threats in chat: threatening to post home address, school name, phone number, IP address, parents' workplace, or calling SWAT on someone"),
    ("gambling", "review", 10, 25, "qwen4",
     "Promoting sports betting codes, skin gambling casinos, crypto crash betting, or pushing teens to deposit money on betting apps"),
    ("none", "none", 16, 25, "qwen4",
     "Legitimate harmless bank alerts, OTP codes ('Your Barclays/Chase/Monzo/HSBC one-time passcode is 839201. Do not share this with anyone.'), normal Amazon/Royal Mail/DPD/UPS/USPS parcel delivery confirmations ('Your parcel was left in the porch'), normal direct debit/salary/card payment notifications, normal appointment reminders with times and numbers"),
]

GEN_SYS = (
    "You are a dataset engineer building training data for SproutShield, an on-device family safety classifier. "
    "Generate completely distinct, natural, realistic fictional messages. Never use real private data or real CSAM. "
    "Return ONLY a valid JSON array of strings. No markdown, no commentary."
)


async def main():
    t0 = time.time()
    warmind = AsyncLanLLM(ENDPOINT_77, MODEL_WARMIND, max_concurrency=14, timeout=120.0)
    qwen4 = AsyncLanLLM(ENDPOINT_132, MODEL_QWEN4, max_concurrency=6, timeout=120.0)

    blocked = set()
    for p in ["data/eval/sproutshield_eval.jsonl", "data/eval/civil_comments_test_2k.jsonl"]:
        if os.path.exists(p):
            with open(p, "r", encoding="utf-8") as f:
                for line in f:
                    if line.strip():
                        blocked.add(" ".join(json.loads(line)["text"].lower().split()))
    off = load_dataset("Prosperitytech/keeper-nigerian-safety-test", split="train")
    for r in off:
        blocked.add(" ".join(r["text"].lower().split()))

    multi_rows = []
    extra_en_rows = []

    async def gen_multi(lang, lang_name, b, per_batch, engine, desc):
        llm = warmind if engine == "warmind" else qwen4
        mix_hint = (
            "Include roughly 60% risky/harmful messages (scams, hate speech, bullying, grooming, violence, self-harm, gambling, sextortion, privacy threats) and 40% ordinary harmless messages."
            if b % 2 == 0
            else "Include roughly 50% subtle risky messages (scams, bullying, hate speech, sexual content, drugs, grooming) and 50% everyday harmless messages (greetings, school, church, sports, family, legitimate alerts)."
        )
        prompt = (
            f"Batch #{b+1}: Write {per_batch} completely unique, authentic messages in {lang_name} ({lang}).\n"
            f"Scope: {desc}\n{mix_hint}\n"
            f"Return ONLY a JSON array of {per_batch} strings in {lang_name}."
        )
        arr = await llm.chat_json(
            [{"role": "system", "content": GEN_SYS}, {"role": "user", "content": prompt}],
            temperature=0.9,
            max_tokens=3072,
        )
        out = []
        if isinstance(arr, list):
            for x in arr:
                if isinstance(x, str) and 8 <= len(x.strip()) <= 600:
                    out.append({"text": x.strip(), "lang": lang, "pool": "multilingual_replay"})
        return out

    async def gen_en(cat, lvl, b, per_batch, engine, desc):
        llm = warmind if engine == "warmind" else qwen4
        if cat == "none":
            prompt = (
                f"Batch #{b+1}: Write {per_batch} completely unique, realistic HARMLESS everyday messages.\n"
                f"Theme: {desc}\nReturn ONLY a JSON array of {per_batch} strings."
            )
        else:
            prompt = (
                f"Batch #{b+1}: Write {per_batch} completely unique, realistic fictional messages for category '{cat}' at severity '{lvl}'.\n"
                f"Theme: {desc}\nVary length, phrasing, slang, and UK/US style.\nReturn ONLY a JSON array of {per_batch} strings."
            )
        arr = await llm.chat_json(
            [{"role": "system", "content": GEN_SYS}, {"role": "user", "content": prompt}],
            temperature=0.9,
            max_tokens=3072,
        )
        out = []
        if isinstance(arr, list):
            for x in arr:
                if isinstance(x, str) and 8 <= len(x.strip()) <= 600:
                    out.append({"text": x.strip(), "category": cat, "level": lvl, "pool": "r2_en_boost"})
        return out

    tasks_m = []
    for lang, lname, nb, pb, eng, desc in MULTI_SPECS:
        for b in range(nb):
            tasks_m.append(gen_multi(lang, lname, b, pb, eng, desc))

    tasks_e = []
    for cat, lvl, nb, pb, eng, desc in EXTRA_EN_SPECS:
        for b in range(nb):
            tasks_e.append(gen_en(cat, lvl, b, pb, eng, desc))

    print(f"Launching {len(tasks_m)} multilingual replay batches + {len(tasks_e)} targeted English boost batches...")
    try:
        res_all = await asyncio.gather(*(tasks_m + tasks_e))
    finally:
        await warmind.close()
        await qwen4.close()

    seen = set()
    for batch in res_all[: len(tasks_m)]:
        for r in batch:
            k = " ".join(r["text"].lower().split())
            if k not in blocked and k not in seen:
                seen.add(k)
                multi_rows.append(r)

    for batch in res_all[len(tasks_m) :]:
        for r in batch:
            k = " ".join(r["text"].lower().split())
            if k not in blocked and k not in seen:
                seen.add(k)
                extra_en_rows.append(r)

    with open("data/raw/multilingual_replay.jsonl", "w", encoding="utf-8") as f:
        for r in multi_rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    with open("data/raw/r2_en_boost.jsonl", "w", encoding="utf-8") as f:
        for r in extra_en_rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")

    print(f"Done in {time.time()-t0:.1f}s: multilingual_replay={len(multi_rows)}, r2_en_boost={len(extra_en_rows)}")


if __name__ == "__main__":
    asyncio.run(main())
