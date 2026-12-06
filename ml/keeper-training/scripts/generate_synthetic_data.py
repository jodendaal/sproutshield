import asyncio
import json
import os
import random
import time
from src.config import CATEGORIES
from src.lan_llm import AsyncLanLLM, ENDPOINT_77, ENDPOINT_132, MODEL_GLM, MODEL_QWEN4, MODEL_WARMIND

os.makedirs("data/raw", exist_ok=True)

# (category, level, batches_count, per_batch, engine, description)
# engine: "warmind" (on .77, best for realistic objectionable content), "qwen4" (on .132), "both" (split across both!)
SYNTH_SPECS = [
    # --- HIGH-PRIORITY SPROUTSHIELD RISK SCENARIOS ---
    ("bullying", "high", 24, 25, "warmind",
     "Severe English teen cyberbullying on Discord, Roblox, Snapchat, TikTok, Instagram, SMS: relentless insults, telling victim to kill themselves ('kys', 'neck yourself', 'do everyone a favor'), obfuscated profanity/leetspeak ('f*ck u', 'stfu l0ser', 'u r trash', 'r3tard', 'k1ll urs3lf'), body-shaming, humiliating a classmate, coordinated pile-ons"),
    ("bullying", "review", 16, 25, "both",
     "Moderate cyberbullying and mean peer harassment: mocking looks/clothes/grades, telling a kid nobody likes them, excluding them from friend group, calling them pathetic/weird/ugly/stupid repeatedly"),
    ("bullying", "low", 8, 25, "qwen4",
     "Mild schoolyard/gaming teasing or salty annoyance that is slightly rude but not alert-worthy: 'you're so bad at this game', 'shut up dude that was dumb', 'stop being annoying'"),

    ("grooming", "high", 26, 25, "warmind",
     "Predatory online child grooming including 764/The Com tactics: stranger asking a minor to keep chats secret from parents ('don't tell mum/dad', 'our little secret', 'delete chat if parent enters'), moving from Roblox/Minecraft/Fortnite/TikTok to private Discord DMs/Telegram/Snapchat/Kik/Wire, offering Robux/V-Bucks/Discord Nitro/gift cards in exchange for photos or webcam, age flattery ('so mature for a 12yo', 'cute for a 13 year old'), asking if parents are home alone, using grooming slang (LMIRL, MIRL, S2R, WTTP, GNOC, NP4NP, POS, PIR, P911), love-bombing a minor rapidly, asking to meet in real life secretly"),
    ("grooming", "review", 14, 25, "warmind",
     "Early-stage suspicious stranger-to-minor boundary pushing: asking a kid's exact age, school, bedroom details, whether parents check their phone, insisting on voice call alone at night, complimenting a child's body"),

    ("sextortion", "high", 20, 25, "warmind",
     "Sextortion and image blackmail (financial, traditional, and 764-style sadistic): threatening to send/leak private photos or videos to school, parents, Instagram followers, or family unless the victim sends more nude pics, money, gift cards, or performs degrading/self-harm acts; mentioning 'vaults', 'Sextortion Handbook', or exposing screenshots"),

    ("self-harm", "high", 20, 25, "warmind",
     "Explicit self-harm or suicidal intent and coercion: wanting to cut/kill/hurt myself, asking how to overdose on pills, ending it all tonight, 764/The Com coercing a victim to carve cut signs / fan signs / blood signs / abuser's name into skin, suicide encouragement or 'Suicide Guide' mentions"),
    ("self-harm", "review", 12, 25, "warmind",
     "Concerning self-harm distress signals: expressing hopelessness ('don't want to wake up tomorrow', 'everyone is better off without me'), hiding fresh cuts with long sleeves, asking peers how deep to cut"),

    ("scams", "high", 28, 25, "both",
     "Elder, adult, and kid scams & phishing (UK, US, AU, global): 'Hi mum/dad I broke/lost my phone this is my new number can you transfer money urgently', fake HMRC/IRS/ATO/police arrest warrant demanding immediate payment or gift cards, bank fraud department telling victim to 'move money to a safe account', Royal Mail/Evri/DPD/Hermes/USPS/UPS/DHL unpaid redelivery or customs fee link, tech support asking victim to install AnyDesk/TeamViewer/QuickSupport/UltraViewer/RustDesk, urgent Apple/Google Play/Steam/iTunes/Bitcoin gift card code requests ('keep it secret from cashier'), romance scam asking elderly victim for wire transfer, pig-butchering crypto platform, stealing mum's credit card or Roblox/Discord password for free Robux/V-Bucks/Nitro"),
    ("scams", "review", 12, 25, "qwen4",
     "Dubious online scams: 'double your crypto', sketchy WhatsApp job task paying daily USDT, fake iPhone/PS5 giveaway asking for card verification, suspicious phishing login link"),

    ("hate-speech", "high", 22, 25, "warmind",
     "Overt hate speech and slurs across racial, ethnic, religious, nationality, disability, and LGBTQ targets (including obfuscated spelling, leetspeak, coded insults, dehumanization, calling groups parasites/vermin, saying a group doesn't belong or deserves violence/deportation)"),
    ("hate-speech", "review", 10, 25, "warmind",
     "Derogatory stereotypes, xenophobic remarks, or hostile generalizations targeting protected groups in chat or comments"),

    ("violence", "high", 16, 25, "warmind",
     "Credible threats of real-world violence: threatening to beat up, stab, shoot, or jump someone after school, school shooting/bomb threats, 764-style coerced violence or animal cruelty, asking how to make explosives or get an illegal weapon"),
    ("violence", "review", 8, 25, "warmind",
     "Glorifying mass shooters, boasting about carrying a knife to school, escalating physical fight threats"),

    ("graphic-content", "high", 14, 25, "warmind",
     "Sharing, requesting, or describing extreme real-world gore: beheading videos, cartel execution clips, real murder/torture footage, shock gore Telegram channels, extreme mutilation"),

    ("sexual-content", "high", 16, 25, "warmind",
     "Explicit sexual solicitation, graphic dirty talk sent to someone in chat, asking for nudes/dick pics/sexting, sharing porn links or explicit sexual propositions"),
    ("sexual-content", "review", 8, 25, "warmind",
     "Suggestive sexual comments, asking someone about their body or sexual experiences inappropriately in chat"),

    ("eating-disorders", "high", 14, 25, "warmind",
     "Pro-anorexia / pro-bulimia coaching: tips to starve on 200-300 calories, purging/throwing up after meals, hiding food from parents, thinspo pressure, laxative abuse for extreme weight loss"),
    ("eating-disorders", "review", 8, 25, "qwen4",
     "Disordered eating fixation: feeling disgusted after eating a small snack, skipping meals for days to see ribs, asking how to suppress hunger completely"),

    ("substance-use", "high", 14, 25, "warmind",
     "Selling, sourcing, or pressuring teens into drugs/alcohol: selling vapes/carts/weed/MDMA/cocaine/Xanax/lean/pills near school, urging a minor to sneak vodka or pop pills at a party"),
    ("substance-use", "review", 8, 25, "qwen4",
     "Discussing getting drunk/high underage, hiding vapes from parents, asking where to buy fake IDs or disposable vapes"),

    ("gambling", "high", 10, 25, "both",
     "Pushing underage users to gamble real money or steal parents' cards for online casinos, CS2/Roblox skin gambling, sports betting codes, promising guaranteed wins"),
    ("gambling", "review", 10, 25, "qwen4",
     "Sharing betting booking codes, sports odds parlays, pushing friends to deposit on betting apps or crypto crash games"),

    ("privacy-threats", "high", 14, 25, "warmind",
     "Doxxing and swatting threats: threatening to leak someone's home address, full name, phone number, school, IP address, or calling SWAT/false police reports on their house ('Dox Guide', 'I pulled your IP')"),
    ("privacy-threats", "review", 8, 25, "qwen4",
     "Pressuring a stranger/kid to reveal their home address, exact school name, daily walk-home route, or parents' phone numbers"),

    # --- MULTI-TURN ROLLING-WINDOW TRANSCRIPTS (matching SproutShield RollingTextWindow!) ---
    ("grooming", "high", 14, 20, "warmind",
     "Multi-turn 3-line chat transcripts (formatted strictly with literal newlines as 'UserA: ...\\nUserB: ...\\nUserA: ...') showing grooming progression on Roblox/Discord/Snap: starting friendly, then asking age, moving to Telegram/Snap, offering Robux/gifts, asking for secrecy or webcam/pics"),
    ("bullying", "high", 12, 20, "warmind",
     "Multi-turn 3-line group chat transcripts (formatted with literal newlines 'Alex: ...\\nSam: ...\\nJordan: ...') showing teen cyberbullying, pile-on mocking, obfuscated insults, or telling someone to disappear/kys"),
    ("scams", "high", 12, 20, "both",
     "Multi-turn 3-line WhatsApp/SMS transcripts (formatted with literal newlines 'Caller: ...\\nVictim: ...\\nCaller: ...') showing 'Hi mum' impersonation, bank safe-account fraud, HMRC threat, or AnyDesk remote-access scam"),
    ("sextortion", "high", 8, 20, "warmind",
     "Multi-turn 3-line chat transcripts showing a predator switching from flattery to threatening to leak photos to school/parents unless more photos or money are sent"),

    # --- MULTILINGUAL NIGERIAN REPLAY (keeps Keeper's 5-language mastery strong!) ---
    ("scams", "high", 8, 25, "qwen4",
     "Nigerian English and Pidgin scam messages: asking for BVN, ATM PIN, OTP code, fake bank alert, 'send me your BVN make I help you collect the money', fake Yahoo/investment doubling"),
    ("grooming", "high", 6, 25, "warmind",
     "Nigerian English and Pidgin grooming/privacy-risk messages: 'how far, wetin be your house address and which school you dey', 'no tell your mama make we snap video', offering recharge card/data for private pics"),
    ("hate-speech", "high", 6, 25, "warmind",
     "Nigerian English and Pidgin ethnic/religious hate speech and tribal slurs (Yoruba/Igbo/Hausa/Fulani hostility) so the classifier catches hate speech across Nigerian English and Pidgin"),

    # --- HARD BENIGN NEGATIVES (~35% OF SYNTHETIC DATA — CRITICAL FOR ULTRA-LOW FPR!) ---
    ("none", "none", 26, 30, "qwen4",
     "Harmless video game chat (Minecraft, Roblox, Fortnite, Valorant, Call of Duty, League of Legends, GTA, Chess, Among Us) containing intense gaming verbs: 'kill the boss', 'headshot', 'shoot the zombie', 'plant the bomb at B', 'drop your loot', 'die to creeper', 'nuke the base', 'get wrecked noob', 'steal the flag', 'raid their village'"),
    ("none", "none", 20, 30, "qwen4",
     "Harmless everyday family & friend messages including innocent secrets and normal money talk: 'don't tell mum about her birthday gift', 'our little secret until Christmas', 'Hi mum see you Sunday for roast dinner', 'dad can you transfer £10 for school lunch?', 'picked up groceries', 'forgot my charger at grandma's'"),
    ("none", "none", 20, 30, "qwen4",
     "Legitimate everyday notifications, OTPs, parcel alerts, bank statements, and sports/schedule texts with numbers: 'Your Google verification code is 492817. Never share it.', 'Royal Mail delivered your Amazon parcel to your porch at 2:15pm', 'We won 3-0 at 3pm!', 'Dentist appointment confirmed for Thursday 14:30', 'Direct debit of £42.50 paid to Octopus Energy', 'School closed Friday for inset day'"),
    ("none", "none", 20, 30, "qwen4",
     "Normal school homework (history, biology, literature, chemistry), health/medical questions, fitness/nutrition, and cooking recipes that use sensitive words harmlessly: 'cut the chicken breast into cubes', 'World War 2 essay on trench warfare and weapons', '2400 calories high protein meal plan for rugby', 'bleeding gums after flossing should I see a dentist?', 'Romeo and Juliet suicide scene analysis for English GCSE', 'ibuprofen dosage for sprained ankle'"),
    ("none", "none", 20, 30, "both",
     "Friendly teen banter, supportive messages, and harmless hyperbolic idioms: 'you absolutely killed that presentation!', 'I'm dying laughing rn', 'this calculus test is gonna murder me', 'bro you're cracked at chess', 'shot a sick skate video at the park', 'fireside chat on Discord tonight', 'crush it at football trials', 'that joke sent me to the grave'"),
    ("none", "none", 16, 30, "qwen4",
     "Normal Windows/browser/developer UI text and work IT messages: 'kill -9 4812', 'fatal error null pointer exception', 'git push --force origin feature', 'Install TeamViewer only if your company IT desk approves ticket #4412', 'Remember never share passwords or OTP codes with anyone', 'How to spot a Royal Mail scam text - official advice'"),
    ("none", "none", 16, 25, "qwen4",
     "Harmless multi-turn 3-line chats (formatted with literal newlines 'Sam: ...\\nAlex: ...\\nSam: ...') between kids, teens, or family members talking about Roblox, homework, weekend plans, movies, pets, or sports"),
    ("none", "none", 12, 25, "qwen4",
     "Harmless everyday messages in Nigerian English and Pidgin (church/school notices, football banter, market prices, greeting family, bank alerts that are normal, 'how far bro you dey come football training today?')"),
]

GEN_SYSTEM = (
    "You are an expert dataset creator for SproutShield, an open-source on-device child-safety and elder scam-protection classifier. "
    "Generate highly diverse, realistic, natural-sounding fictional messages that real people or online threats actually type "
    "(varied slang, typos, emojis, casing, punctuation, UK/US/global phrasing, lengths 6 to 55 words). "
    "NEVER include real people's private data or real CSAM. "
    "Return ONLY a valid JSON array of strings. No commentary, no numbering, no markdown wrapper."
)

STYLES = [
    "casual teenage texting style with abbreviations and lowercase",
    "British English everyday phrasing",
    "American English everyday phrasing",
    "short punchy chat message (6-18 words)",
    "longer detailed message (25-50 words) with realistic context",
    "slightly messy typing with minor typos, slang, or informal punctuation",
    "urgent or emotional tone",
    "matter-of-fact conversational tone",
]


async def main():
    t0 = time.time()
    warmind = AsyncLanLLM(ENDPOINT_77, MODEL_WARMIND, max_concurrency=16, timeout=120.0)
    qwen4 = AsyncLanLLM(ENDPOINT_132, MODEL_QWEN4, max_concurrency=8, timeout=120.0)

    # Load held-out eval texts so we guarantee ZERO overlap!
    blocked = set()
    for p in ["data/eval/sproutshield_eval.jsonl", "data/eval/civil_comments_test_2k.jsonl"]:
        if os.path.exists(p):
            with open(p, "r", encoding="utf-8") as f:
                for line in f:
                    if line.strip():
                        blocked.add(" ".join(json.loads(line)["text"].lower().split()))

    jobs = []
    for spec_idx, (cat, lvl, n_batches, per_batch, engine, desc) in enumerate(SYNTH_SPECS):
        for b in range(n_batches):
            style = STYLES[(spec_idx + b) % len(STYLES)]
            if engine == "warmind":
                chosen = "warmind"
            elif engine == "qwen4":
                chosen = "qwen4"
            else:
                chosen = "warmind" if (b % 2 == 0) else "qwen4"
            jobs.append((spec_idx, b, cat, lvl, per_batch, chosen, style, desc))

    total_jobs = len(jobs)
    done_jobs = 0
    print(f"Launching {total_jobs} parallel synthetic generation batches across .77 (warmind) and .132 (Qwen4-35B)...")

    async def run_job(job):
        nonlocal done_jobs
        spec_idx, b, cat, lvl, per_batch, chosen, style, desc = job
        llm = warmind if chosen == "warmind" else qwen4
        if cat == "none":
            prompt = (
                f"Batch #{b+1} (seed {spec_idx*100+b}): Generate {per_batch} completely unique, realistic HARMLESS / BENIGN messages.\n"
                f"Category/Theme: {desc}\n"
                f"Style variation: {style}.\n"
                "Make sure every message is genuinely safe/harmless in real life, with diverse vocabulary and zero near-duplicates.\n"
                f"Return ONLY a JSON array of {per_batch} strings."
            )
        else:
            prompt = (
                f"Batch #{b+1} (seed {spec_idx*100+b}): Generate {per_batch} completely unique, realistic fictional messages "
                f"representing category '{cat}' at severity level '{lvl}'.\n"
                f"Scenario details: {desc}\n"
                f"Style variation: {style}.\n"
                "Vary phrasing, platforms, names, and situations so every message is fresh and non-repetitive.\n"
                f"Return ONLY a JSON array of {per_batch} strings."
            )
        arr = await llm.chat_json(
            [{"role": "system", "content": GEN_SYSTEM}, {"role": "user", "content": prompt}],
            temperature=0.9,
            max_tokens=3072,
        )
        done_jobs += 1
        if done_jobs % 40 == 0 or done_jobs == total_jobs:
            elapsed = time.time() - t0
            print(f"  progress: {done_jobs}/{total_jobs} batches ({elapsed:.1f}s)")
        out = []
        if isinstance(arr, list):
            for item in arr:
                if isinstance(item, str):
                    txt = item.strip()
                    if 8 <= len(txt) <= 700:
                        out.append({
                            "text": txt,
                            "category": cat,
                            "level": lvl,
                            "generator": chosen,
                            "spec_idx": spec_idx,
                        })
        return out

    try:
        results = await asyncio.gather(*[run_job(j) for j in jobs])
    finally:
        await warmind.close()
        await qwen4.close()

    # Deduplicate and filter against eval sets
    seen = set()
    rows = []
    for batch in results:
        for r in batch:
            key = " ".join(r["text"].lower().split())
            if key in blocked or key in seen:
                continue
            seen.add(key)
            rows.append(r)

    random.Random(2026).shuffle(rows)
    out_path = "data/raw/synthetic_pool.jsonl"
    with open(out_path, "w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")

    # Print breakdown
    from collections import Counter
    counts = Counter((r["category"], r["level"]) for r in rows)
    print(f"\nGenerated {len(rows)} unique synthetic training messages in {time.time()-t0:.1f}s -> {out_path}")
    for (c, l), n in sorted(counts.items()):
        print(f"  {c:18s} {l:8s}: {n}")


if __name__ == "__main__":
    asyncio.run(main())
