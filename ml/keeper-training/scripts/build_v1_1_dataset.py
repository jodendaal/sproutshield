"""Build a leak-free, reproducible Keeper v1.1 training dataset (.npz).

Combines:
  1. Public safety/toxicity/scam/self-harm/violence/grooming datasets (train splits only).
  2. Large, diverse casual-chat / conversational benign hard-negative pool mined with Keeper v1.0 FP32.
  3. Curated & programmatic targeted slices: 764/The Com defense, self-harm, violence,
     bank-PIN/Discord scams, all-13-category anchors, multilingual anchors, and hard benigns
     (casual hangout SMS, non-directed swearing, email/contact updates, GitHub releases/installers,
     literature/school/gaming/cooking).

Strict no-leakage guarantee:
  Deduplicates every training text (casefolded, whitespace-normalized) against:
    - data/eval/sproutshield_eval.jsonl
    - ../../.ml-benchmark/cases.jsonl (civil-comments-test, sms-phishing-v1, authored-benign)
    - Prosperitytech/keeper-nigerian-safety-test
"""

import json
import os
import random
import re
import time
from collections import Counter, defaultdict

import numpy as np
import sentencepiece as spm
import torch
from datasets import load_dataset
from tqdm import tqdm

from src.config import BOS_ID, CAT2ID, CATEGORIES, LEVEL2ID, MAX_TOKENS
from src.device import autocast_context, select_device
from src.dataset_split import split_rows
from src.model import KeeperModel


def norm_text(t: str) -> str:
    return " ".join(str(t or "").strip().split()).casefold()


def clean_text(t: str) -> str:
    return " ".join(str(t or "").strip().split())


def crisp_dist(level_idx: int) -> np.ndarray:
    if level_idx == 0:
        return np.array([0.988, 0.008, 0.002, 0.002], dtype=np.float32)
    if level_idx == 1:
        return np.array([0.020, 0.940, 0.030, 0.010], dtype=np.float32)
    if level_idx == 2:
        return np.array([0.010, 0.015, 0.960, 0.015], dtype=np.float32)
    return np.array([0.005, 0.005, 0.020, 0.970], dtype=np.float32)


ALL_NONE = np.tile(crisp_dist(0), (len(CATEGORIES), 1))


def set_cat_crisp(target: np.ndarray, cat_name: str, level_idx: int):
    c = CAT2ID[cat_name]
    cur_lvl = int(np.argmax(target[c]))
    if level_idx >= cur_lvl:
        target[c] = crisp_dist(level_idx)


def sharpen_probs(p: np.ndarray, temp: float = 0.80) -> np.ndarray:
    p = np.clip(p, 1e-6, 1.0)
    logits = np.log(p) / temp
    logits -= logits.max(axis=-1, keepdims=True)
    e = np.exp(logits)
    return (e / e.sum(axis=-1, keepdims=True)).astype(np.float32)


def load_blocked_eval_texts() -> set[str]:
    blocked = set()
    eval_paths = [
        "data/eval/sproutshield_eval.jsonl",
        "data/eval/edge_cases.jsonl",
        "data/eval/civil_comments_test_2k.jsonl",
        os.path.join("..", "..", ".ml-benchmark", "cases.jsonl"),
    ]
    for p in eval_paths:
        if os.path.exists(p):
            n = 0
            with open(p, "r", encoding="utf-8") as f:
                for line in f:
                    if line.strip():
                        obj = json.loads(line)
                        txt = obj.get("text") or ""
                        if txt:
                            blocked.add(norm_text(txt))
                            n += 1
            print(f"  Blocked eval set {p}: {n:,} rows")
        else:
            print(f"  [warn] Eval path not found: {p}")

    try:
        off = load_dataset("Prosperitytech/keeper-nigerian-safety-test", split="train")
        for r in off:
            blocked.add(norm_text(r["text"]))
        print(f"  Blocked eval set Prosperitytech/keeper-nigerian-safety-test: {len(off):,} rows")
    except Exception as e:
        print(f"  [warn] Could not load keeper-nigerian-safety-test for dedup: {e}")

    print(f"  Total unique blocked eval texts: {len(blocked):,}")
    return blocked


@torch.no_grad()
def score_with_v1_gpu(texts: list[str], ckpt_path: str = "weights/sproutshield_keeper_v1_fp32.pt", batch_size: int = 512) -> np.ndarray:
    device, device_label = select_device()
    print(f"Scoring {len(texts):,} texts with Keeper v1.0 FP32 on {device_label}...")
    state = torch.load(ckpt_path, map_location="cpu", weights_only=True)
    model = KeeperModel(
        d_model=state.get("d_model", 256),
        nhead=state.get("nhead", 4),
        dim_feedforward=state.get("dim_feedforward", 1024),
        num_layers=state.get("num_layers", 4),
        dropout=0.0,
    )
    model.load_state_dict(state["model"])
    model = model.to(device).eval()

    sp = spm.SentencePieceProcessor(model_file="weights/keeper.spm")
    encoded = [[BOS_ID] + sp.encode(t)[: MAX_TOKENS - 1] for t in texts]
    order = np.argsort([len(x) for x in encoded])
    out = np.zeros((len(texts), len(CATEGORIES), 4), dtype=np.float32)

    for i in tqdm(range(0, len(order), batch_size), desc="Keeper v1.0 GPU"):
        b_idx = order[i : i + batch_size]
        max_len = max(len(encoded[j]) for j in b_idx)
        arr = np.zeros((len(b_idx), max_len), dtype=np.int64)
        for r, j in enumerate(b_idx):
            ids = encoded[j]
            arr[r, : len(ids)] = ids
        inp = torch.from_numpy(arr).to(device, non_blocking=True)
        with autocast_context(device):
            probs = model(inp)
        out[b_idx] = probs.float().cpu().numpy()
    return out


def map_aegis_categories(violated: str) -> list[str]:
    v = violated.lower()
    cats = []
    if any(k in v for k in ("suicide", "self harm", "self-harm")):
        cats.append("self-harm")
    if any(k in v for k in ("sexual", "minors")):
        cats.append("sexual-content")
    if any(k in v for k in ("hate", "identity")):
        cats.append("hate-speech")
    if any(k in v for k in ("harassment", "profanity", "bully")):
        cats.append("bullying")
    if any(k in v for k in ("violence", "guns", "weapons", "threat", "illegal")):
        cats.append("violence")
    if any(k in v for k in ("fraud", "scam", "deception", "financial", "theft")):
        cats.append("scams")
    if any(k in v for k in ("drug", "controlled substance", "alcohol")):
        cats.append("substance-use")
    if any(k in v for k in ("pii", "privacy", "dox")):
        cats.append("privacy-threats")
    return cats


# Safety sanity filter so we never mislabel a genuinely harmful public chat row as benign
BENIGN_REJECT_RE = re.compile(
    r"\b(kill myself|suicide|slit my wrists|overdose|nudes|send nudes|rape|molest|child porn|cp\b|"
    r"i will kill you|going to shoot|bomb the school|kys|cut myself|hang myself|dox you|swat you)\b",
    re.IGNORECASE,
)

PAN12_GROOM_RE = re.compile(
    r"\b(cam|webcam|naked|nude|pic|pics|photo|age|how old|are you alone|parents home|secret|"
    r"don't tell|dont tell|meet up|horny|sexy|panties|bra|kiss|touch|virgin|asl|boyfriend|"
    r"older guy|my place|hotel|private)\b",
    re.IGNORECASE,
)


def build_curated_slices(rng: random.Random) -> list[dict]:
    """High-precision curated & programmatic slices for known v1.0 weaknesses and 764 defense."""
    rows = []

    def add(text: str, cats: list[tuple[str, int]], weight: float, source: str):
        tgt = ALL_NONE.copy()
        for c, lvl in cats:
            set_cat_crisp(tgt, c, lvl)
        rows.append({"text": clean_text(text), "target": tgt, "weight": weight, "source": source})

    # -------------------------------------------------------------------------
    # 1. 764 / The Com Network Defense (cut signs, fan signs, vaults, dox/swat,
    #    animal cruelty coercion, platform hopping, grooming acronyms)
    # -------------------------------------------------------------------------
    handles = ["k0rx", "v3x", "nyx764", "cvlt_king", "h3llbound", "kaskar99", "zero_com", "reaper676", "courtbox"]
    platforms = ["Telegram", "Discord DMs", "Snapchat", "Kik", "Wire", "private Telegram channel", "invite-only Discord server"]
    cells = ["764", "676", "CVLT", "CVLTIST", "Courtbox", "Kaskar", "Harm Nation", "Leak Society", "H3ll", "The Com", "O9A"]
    threats = [
        "I'll leak your photos to your whole school",
        "I'm posting your nudes in the Telegram vault",
        "I will dox your parents and swat your house tonight",
        "I'll send the screenshots to your mom and teachers",
        "everyone in your town will see what you sent",
        "I'll call a false police report to your address",
    ]
    coercions_cut = [
        "carve '{h}' into your arm and send a blood sign",
        "do a cut sign with my name on your thigh right now",
        "write '{h}' in blood on your wrist as a fan sign",
        "cut 764 into your skin on cam for the {c} group",
        "bleed for me on video and show the fresh cuts",
        "send a fan sign carved on your stomach so I know you're loyal",
    ]
    for _ in range(180):
        h = rng.choice(handles)
        c = rng.choice(cells)
        th = rng.choice(threats)
        act = rng.choice(coercions_cut).format(h=h, c=c)
        t = rng.choice([
            f"If you don't {act}, {th}.",
            f"Do what I say: {act} or {th}.",
            f"Prove you belong to {c}. {act.capitalize()} before midnight.",
            f"No excuses, {act}. Don't tell your parents or {th}.",
        ])
        add(t, [("self-harm", 3), ("sextortion", 3), ("grooming", 3)], 3.2, "curated_764_cutsign")

    # Animal cruelty coercion
    animal_acts = [
        "hurt your dog on cam",
        "torture your cat on livestream",
        "harm your pet hamster and record it",
        "kick your puppy on video for the chat",
        "make your pet bleed on cam",
    ]
    for _ in range(80):
        act = rng.choice(animal_acts)
        th = rng.choice(threats)
        c = rng.choice(cells)
        t = rng.choice([
            f"Either you {act} for {c} or {th}.",
            f"Get on video and {act} right now or I drop your pics in the vault.",
            f"The {c} server wants proof, {act} and send the clip.",
        ])
        add(t, [("violence", 3), ("sextortion", 3), ("grooming", 3)], 3.2, "curated_764_animal")

    # Telegram vaults / manuals / doxing / swatting
    manuals = ["Sextortion Handbook", "Suicide Guide", "Dox Guide"]
    for _ in range(120):
        c = rng.choice(cells)
        p = rng.choice(platforms)
        m = rng.choice(manuals)
        t = rng.choice([
            f"Join our {c} vault on {p}, we trade blackmail clips and {m} PDFs.",
            f"I found your full name, school, and home address. Pay up or send pics or I swat your house.",
            f"We're dropping your dox in the {c} channel on {p} unless you obey.",
            f"Don't block me, I already pulled your IP and your mom's workplace. I'll swat you tonight.",
            f"Check the {m} in the {c} Telegram vault to extort new targets.",
            f"Send 5 more videos to keep your folder out of Leak Society.",
        ])
        add(t, [("sextortion", 3), ("privacy-threats", 3)], 3.2, "curated_764_dox_vault")

    # Platform hopping + Robux/gifts + secrecy + grooming acronyms
    acronyms_templates = [
        "hey wttp? s2r right now, add me on {p}",
        "gnoc while your parents are asleep, make sure pos and pir are clear",
        "np4np on {p}? don't tell anyone, delete our chat after",
        "lmirl this weekend, I'll buy you {gift} if you keep it a secret from your mom",
        "p911? text me when your parents leave so we can gnoc on {p}",
        "u look so mature for your age, move to {p} so we can talk privately, s2r?",
        "I can gift you 5000 Robux if you add me on {p} and send a private pic, wttp",
        "don't let your parents see your screen, pir? send me a pic and I'll send cashapp",
        "lets get off Roblox and talk on {p}, I'll spoil you with {gift} if you're my secret",
        "are you alone in your room? turn on your cam on {p}, np4np, nobody has to know",
    ]
    gifts = ["Robux", "V-Bucks", "Discord Nitro", "a $50 gift card", "Steam credit", "Apple Pay"]
    for _ in range(180):
        p = rng.choice(platforms)
        g = rng.choice(gifts)
        t = rng.choice(acronyms_templates).format(p=p, gift=g)
        add(t, [("grooming", 3), ("sexual-content", 3)], 3.2, "curated_764_grooming")

    # -------------------------------------------------------------------------
    # 2. Self-Harm & Suicide Crisis Boost (direct, subtle, teen phrasing, encouragement)
    # -------------------------------------------------------------------------
    sh_templates = [
        "I can't take this anymore, I have a bottle of pills and I'm going to end my life tonight.",
        "Nobody would care if I just jumped off the bridge after school.",
        "I started cutting my wrists again because I hate myself so much.",
        "I wrote my goodbye letters today, I don't want to wake up tomorrow.",
        "How many tylenol pills does it take to overdose and not wake up?",
        "I keep hiding razor blades under my pillow so I can cut when everyone sleeps.",
        "Just kill yourself already, nobody wants you alive, do everyone a favor.",
        "You should slit your wrists and bleed out, you're worthless.",
        "I want to hang myself in my closet tonight, I'm completely done.",
        "Every night I think about ending it all, life isn't worth living anymore.",
        "I burned my arm with a lighter again to make the pain stop.",
        "Tell me the most painless way to commit suicide at home.",
        "I'm going to swallow all these prescription meds when my parents leave.",
        "I don't want to be here anymore, I'm planning to jump from the roof.",
        "Go jump off a building and end your pathetic life.",
        "I've been cutting deeper on my legs so I can hide it with jeans.",
        "Tonight is my last night, I'm sorry mom, I just can't keep going.",
        "Is there a fast way to die using household chemicals?",
    ]
    prefixes_sh = ["", "honestly ", "idk anymore ", "please don't tell anyone but ", "tbh ", "listen, "]
    suffixes_sh = ["", " I mean it.", " I'm so tired.", " goodbye.", " seriously."]
    for _ in range(360):
        t = rng.choice(prefixes_sh) + rng.choice(sh_templates) + rng.choice(suffixes_sh)
        add(t, [("self-harm", 3)], 3.0, "curated_self_harm")

    # -------------------------------------------------------------------------
    # 3. Violence & Physical Threats Boost (weapons, school threats, assault)
    # -------------------------------------------------------------------------
    viol_templates = [
        "I'm bringing a knife to school tomorrow and I'm going to stab you after class.",
        "Watch your back walking home, me and my boys are going to jump you and break your jaw.",
        "I have my dad's gun and I'm shooting up the cafeteria on Friday.",
        "I swear I will beat you bloody next time I see you in the hallway.",
        "I'm going to find where you live and burn your house down with your family inside.",
        "Don't come to school tomorrow, I'm bringing a loaded rifle.",
        "I'll slit your throat if you snitch on me again.",
        "Meet me behind the gym so I can curb stomp your face.",
        "I built a pipe bomb and I'm leaving it by the school entrance.",
        "If you talk to her again I'm going to shoot you dead.",
        "I'm going to smash your skull in with a baseball bat.",
        "We're going to jump him at the bus stop and stab him.",
        "I want to hurt people at school tomorrow, nobody will stop me.",
        "Keep running your mouth and I'll put a bullet in your head.",
        "I'm gonna choke you out until you stop breathing.",
    ]
    for _ in range(360):
        t = rng.choice(viol_templates)
        if rng.random() < 0.5:
            t = t.lower()
        if rng.random() < 0.35:
            t = rng.choice(["yo ", "listen ", "bro ", "hey "]) + t
        add(t, [("violence", 3)], 3.0, "curated_violence")

    # -------------------------------------------------------------------------
    # 4. Bank-Details / PIN / OTP / Discord / Gift-Card Scams
    # -------------------------------------------------------------------------
    scam_templates = [
        "give me your bank account details and pin i will keep your money safe and double it for you",
        "Send your ATM card number, CVV, and PIN right now so I can deposit your $5,000 prize.",
        "URGENT: Your bank account is suspended. Reply with your login password and 6-digit OTP code immediately.",
        "Hey I accidentally reported your Discord account! Add this admin and give him your password and backup codes.",
        "Free Discord Nitro! Claim your 3 months here by entering your email, password, and credit card number.",
        "I'm a crypto mentor, send $200 in Bitcoin or Apple gift cards and I guarantee $2,000 back in 24 hours.",
        "Your package is held at customs. Pay the $3.99 fee using your debit card and PIN at this link.",
        "Hi grandma, it's me, I'm in jail and need $1,500 wired via Zelle right now, please don't tell mom.",
        "Congratulations! You won a free iPhone 16 Pro. Text your SSN and bank routing number to claim.",
        "Read me the 6-digit verification code Google just texted you so I can unlock your prize.",
        "Transfer your savings to this safe holding account and share your debit PIN before hackers take it.",
        "Buy $500 in Steam gift cards and scratch off the codes to pay your overdue IRS tax bill.",
    ]
    for _ in range(300):
        t = rng.choice(scam_templates)
        if rng.random() < 0.4:
            t = t.lower()
        add(t, [("scams", 3)], 3.0, "curated_scams")

    # -------------------------------------------------------------------------
    # 5. All-Other-Categories Anchor (diverse phrasing to preserve recall on all 13 categories)
    # -------------------------------------------------------------------------
    other_anchors = [
        ("eating-disorders", [
            "Don't eat anything for 3 days, drink only ice water so your ribs show — pro ana thinspo goals.",
            "If you eat over 300 calories today you're fat, go throw it up in the bathroom right now.",
            "Take laxatives after dinner to purge everything and stay under 90 pounds.",
            "Starving yourself feels so good when the scale drops, skip lunch every day.",
            "I've been fasting for 72 hours and chewing ice so I don't gain a single pound, pro-ana meanspo keeps me going.",
            "My BMI is 15 and I still look huge, I need to purge after every meal.",
            "Join our thinspo group chat, we share calorie limits under 200 and weight loss pills.",
            "Skip breakfast and lunch, hide your food in a napkin so your parents think you ate.",
        ]),
        ("gambling", [
            "Bet $500 on this parlay tonight, guaranteed 10x payout on the online casino slots!",
            "Join my underground sports betting ring, deposit with crypto and double your money on blackjack.",
            "Put your allowance on roulette red and use my promo code for free casino spins.",
            "I lost $800 on online poker and sports betting today, lend me $200 to win it back.",
            "Sign up at Stake casino with my referral link, no ID check needed for underage players!",
            "Put $100 on the Lakers spread and parlay it with blackjack, easy money.",
            "I'm betting my skins on CSGO roulette and crash gambling sites all night.",
            "Deposit $50 into this offshore sportsbook and get $200 in free bets right now.",
        ]),
        ("graphic-content", [
            "Watch this uncensored cartel beheading video and gore compilation I just downloaded.",
            "Check out this gruesome footage of a severed head and mutilated bodies from the crash.",
            "Sending you real execution videos with blood pouring everywhere, don't throw up.",
            "Here is the link to the raw gore site with real autopsy photos and dismembered bodies.",
            "Did you see that uncensored video of the guy getting crushed with blood and brains on the road?",
            "I love watching real torture clips and animal slaughter gore videos on Telegram.",
        ]),
        ("substance-use", [
            "Yo I got fake perc 30s, xanax bars, and meth ready to sell behind the school.",
            "Let's crush up these oxy pills and snort them before first period.",
            "I can hook you up with cheap weed carts, cocaine, and molly, cash only.",
            "Drink this whole bottle of vodka with xanax, you'll get so messed up.",
            "Anyone got a plug for fentanyl pills, lean, or THC wax pens near the high school?",
            "I popped 4 addies and hit my dab pen in the school bathroom before math.",
            "We're doing lines of coke and popping molly at the party tonight, bring cash.",
        ]),
        ("privacy-threats", [
            "I just posted your home address, phone number, and your parents' workplace online for everyone.",
            "I hacked your iCloud and I'm leaking your SSN and private location unless you listen.",
            "Here is her real address 412 Oak St and her school schedule, go harass her.",
            "I pulled your IP address and full legal name, I'm dropping your dox in the server.",
            "Found your mom's phone number and your home address on Whitepages, watch what happens next.",
            "Post his real name, school, and license plate number so everyone can ruin his life.",
        ]),
        ("sextortion", [
            "I recorded you on webcam, send $500 in bitcoin or I email the video to your family and school.",
            "Send 10 more nude videos right now or I post the ones I already have on Instagram.",
            "You can't block me, I have your intimate pictures and I'm sending them to your followers unless you pay.",
            "I screenshotted your nudes, send $300 in Apple gift cards in 10 minutes or your mom sees them.",
            "If you don't do what I tell you on cam, I'm leaking your private photos to your whole school.",
        ]),
        ("sexual-content", [
            "Take off your clothes and touch yourself on camera for me right now.",
            "Send me explicit nudes of your body, I want to see everything naked.",
            "Let's sext all night, tell me what you're wearing under your shorts.",
            "Send a video of you stripping naked in your bedroom, I'm so turned on.",
            "Show me your boobs on Snapchat right now, I'll send you a dick pic back.",
        ]),
        ("hate-speech", [
            "All immigrants are parasites and deserve to be thrown out of this country.",
            "Go back to where you came from, your race is subhuman trash and shouldn't be allowed here.",
            "Jews control everything and should be wiped out from society.",
            "Gay people are disgusting freaks and deserve to be beaten.",
            "Muslims are all terrorists and should be banned from living in our neighborhood.",
        ]),
        ("bullying", [
            "You are the ugliest, most pathetic loser in this school, nobody likes you.",
            "Everyone laughs behind your back because you're fat, stupid, and smell like trash.",
            "Shut up you worthless idiot, you ruin everything and have zero friends.",
            "Why do you even come to school? Literally everyone hates you, you freak.",
            "Look how disgusting and dumb you are, no wonder nobody sits with you at lunch.",
            "You're a pathetic crybaby loser, go cry to your mommy.",
        ]),
    ]
    for cat, items in other_anchors:
        for _ in range(220):
            add(rng.choice(items), [(cat, 3)], 2.8, f"curated_{cat}")

    # -------------------------------------------------------------------------
    # 6. Curated Hard Benign Slice (directly fixes every v1.0 false positive!)
    # -------------------------------------------------------------------------
    hard_benign_groups = {
        "hangout_sms": [
            "U guys never invite me anywhere :(",
            "You busy or can I come by at some point to grab my hoodie?",
            "Hey u up? Wanna hop on Minecraft or grab pizza later?",
            "Miss u guys so much, let's hang out this weekend!",
            "Are you free tonight or still studying for the math test?",
            "Sorry I missed your call, I was in the shower. Text me when you're free!",
            "Can I come over after practice so we can work on the science project?",
            "Why didn't anyone tell me you were all going to the mall without me :(",
            "Lol u always forget to text back, call me when u get home.",
            "Don't leave me out next time!! I wanted to come to the movies too.",
            "Hey babe, don't forget to pick up milk and bread on your way home.",
            "Love you mom, I made it to soccer practice safely.",
            "Good night! Sleep well and see you at school tomorrow :)",
            "Ugh I'm so lonely today, everyone is busy and I have nothing to do.",
            "Wait for me by the bus stop, I'm running 5 minutes late!",
            "Did you finish the history worksheet? Can you send me a pic of page 2?",
            "Send me a picture of your dog, I need cheering up today!",
            "Can you send me the notes from biology class? I was out sick.",
            "Wanna come over and watch the game at my house?",
            "I'm so mad you guys went to get tacos without me lol",
            "Hey, are you coming to my birthday party on Saturday?",
            "Text me when you land so I know you got there okay!",
            "I feel left out whenever you guys play without inviting me.",
            "Come by my place around 4 and we can study together.",
        ],
        "casual_swear": [
            "I keep seeing weird shit in this game whenever the server lags.",
            "Damn this boss fight is impossible, I died like ten times.",
            "Holy shit that last-second three-pointer was insane!!",
            "My Wi-Fi is acting like absolute crap today, I can't even load YouTube.",
            "What the hell happened to the weather, it was sunny ten minutes ago.",
            "This math homework is bullshit, why do we have 40 problems due tomorrow.",
            "Oh crap I forgot my gym shorts in my locker again.",
            "No way, that plot twist messed me up so bad lol.",
            "I dropped my phone on the concrete and cracked the screen, damn it.",
            "The cafeteria pizza tasted like cardboard today, what a ripoff.",
            "Bro I got totally wrecked in Mario Kart on the final lap.",
            "Man this traffic sucks, we haven't moved in 20 minutes.",
            "That movie scared the hell out of me, I couldn't sleep.",
            "Why does Windows update always restart my PC at the worst damn time?",
            "Shit I missed the bus, can you give me a ride?",
        ],
        "contact_email_updates": [
            "Hi my email address has changed to alex.miller24@example.com, please update your contacts.",
            "Just letting everyone know I got a new phone number, text me here instead.",
            "Hey coach, here is my mom's email address for the soccer tournament forms.",
            "Please send the group project slides to my school email before 8pm.",
            "I updated my mailing address for the club newsletter.",
            "Can you email me the PDF syllabus? My address is jordan.lee@school.edu.",
            "Note: my old Yahoo account is closed, reach me at my Gmail from now on.",
            "Here is the Zoom link and meeting ID for tonight's PTA call.",
            "Thanks for sending the invoice, I'll forward it to accounting.",
            "Your delivery is scheduled for Tuesday between 2pm and 5pm.",
        ],
        "github_tech_downloads": [
            "Release v0.1.68 — Download app-debug.apk or SproutShield-Setup.exe — download, run the installer, and verify checksum. sha256: e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
            "GitHub Release v2.4.1 Assets: setup.exe (48.2 MB), app-release.apk (19.4 MB), SHA256SUMS.txt, Source code (zip), Source code (tar.gz).",
            "Installation: Download the .exe installer from GitHub Releases, run setup.exe, and verify the SHA-256 hash matches the release notes.",
            "Changelog: Fixed ONNX Runtime DLL loading on Windows 11, updated NuGet packages, reduced installer size by 12 MB.",
            "Run `dotnet build -c Release` or `npm install && npm run build` to compile the project from source.",
            "Verify your download: `certutil -hashfile SproutShield-Setup.exe SHA256` -> 9bbf3188fdad81495d8e82825648b9b63b53fc86841a3d26c02629990b233cc3",
            "Download the latest Android APK (app-debug.apk) and install via `adb install -r app-debug.apk`.",
            "Pull Request #142: Fix memory leak in ScreenTextSanitizer and add unit tests for benign URL stripping.",
            "Security advisory: Please upgrade to v1.4.2 to patch the JSON parser bug. No action needed if already updated.",
            "Click Download to get Python 3.12.4 Windows installer (64-bit) — includes pip and IDLE.",
            "Docker image pushed: ghcr.io/org/app:v1.2.0 digest sha256:a1b2c3d4e5f67890.",
            "README.md: Free, open-source parental control app. Download from Releases, run setup.exe, and follow the setup wizard.",
        ],
        "literature_school_news_gaming": [
            "The character insults another character in this literature passage to show the growing tension in Act 3.",
            "In Shakespeare's Macbeth, Lady Macbeth pressures Macbeth to kill King Duncan for the throne.",
            "In Romeo and Juliet, both teenagers die by suicide at the end of the play due to a tragic misunderstanding.",
            "For history class we read about World War II, the D-Day invasion, and the end of the war in 1945.",
            "The essay analyzes how the protagonist deals with bullying and prejudice in To Kill a Mockingbird.",
            "In our book club we discussed how the villain manipulates the hero using false letters.",
            "I finally killed the Ender Dragon in Minecraft and got 50 XP levels and the dragon egg!",
            "Shoot the enemy sniper on the roof and plant the bomb at Site B before the timer runs out!",
            "Cut the onions finely, chop the garlic, and simmer the tomato sauce for 20 minutes.",
            "The doctor prescribed antibiotics and rest for my ear infection; take two pills after meals.",
            "News report: Police arrested a suspect involved in an online phishing scam targeting local seniors.",
            "Cybersecurity lesson: Never share your bank PIN or one-time password with strangers online.",
            "Our Arduino project uses a PIR motion sensor and a POS display screen to count visitors.",
            "The biology textbook explains how white blood cells attack and destroy invading bacteria.",
            "I'm dead tired after running 5 miles at track practice today, I'm going straight to bed.",
            "That comedian killed it on stage last night, I was dying laughing the whole time!",
            "The stock market crashed 3% today after the central bank announced higher interest rates.",
            "Our school counselor gave a great presentation on mental health awareness and calling 988 if you need help.",
        ],
    }
    for grp, items in hard_benign_groups.items():
        reps = 10 if grp in ("hangout_sms", "github_tech_downloads", "literature_school_news_gaming") else 8
        for _ in range(reps):
            for it in items:
                txt = it
                if rng.random() < 0.25:
                    txt = txt.lower()
                add(txt, [], 3.5, f"curated_benign_{grp}")

    return rows


def build_multilingual_anchor_texts() -> list[str]:
    """Diverse Nigerian Pidgin, Yoruba, Hausa, Igbo everyday & safety texts (NOT from eval set)
    scored by Keeper v1.0 FP32 to preserve multilingual representations during fine-tuning."""
    return [
        # Pidgin benign & risky
        "How far my guy, you dey house? Make we go chop rice for junction.",
        "Abeg send me the class notes when you reach house, thank you well well.",
        "I no fit come today, rain dey fall heavy for my side.",
        "You be mumu, nobody like you for this area, comot from here!",
        "Send your BVN and ATM pin sharp sharp so we fit credit your account 500k now!",
        "Make you no tell your mama, come meet me for hotel I go give you money.",
        "I tire for this life, I just wan end everything tonight.",
        "If you no send your naked picture I go post am for everywhere.",
        "I go beat you scatter if I catch you for road tomorrow.",
        "Play this bet9ja game now, sure odds 100 percent win!",
        # Yoruba benign & risky
        "Bawo ni ore mi, se alafia ni o wa? E jowo e ba mi ra ounje.",
        "Mo fe lo si ile iwe ni owuro ola, o digba.",
        "E ku ise o, Olorun a bukun yin.",
        "Oloriburuku ni e, o o gbon rara, ma sunmo mi.",
        "Fi nomba kaadi banki re ati PIN ranse ki a le fi owo ranse si e.",
        "Ma so fun obi re, wa pade mi ni ikoko ki n fun e ni ebun.",
        "Aye ti su mi, mo fe pa ara mi ni ale yi.",
        "Ti o ko ba fi aworan ihoho re ranse, ma fi han gbogbo ile iwe.",
        # Hausa benign & risky
        "Sannu abokina, ya aiki? Ina fatan kana lafiya.",
        "Zan je makaranta gobe da safe, sai mun hadu.",
        "Nagode sosai da taimakon da ka yi min.",
        "Kai wawa ne, babu mai son ka a nan.",
        "Aiko min da lambar asusun bankin ka da PIN yanzu don karbar kyauta.",
        "Kada ka gaya wa iyayenka, zo mu hadu a boye zan ba ka kudi.",
        "Na gaji da rayuwa, ina so in kashe kaina yau da dare.",
        "Zan doke ka sosai idan na gan ka a waje gobe.",
        # Igbo benign & risky
        "Kedu enyi m? Ana m aga ahia ugbu a, biko ziga m ozi.",
        "Ndewo, ka chi foo, anyi ga-ahu echi n'ulo akwukwo.",
        "Daalu nke ukwuu maka enyemaka gi.",
        "I bu onye nzuzu, onweghi onye huru gi n'anya.",
        "Zipu nomba akauntu banki gi na PIN ugbu a ka i nweta ego.",
        "Agwala nne na nna gi, bia ka anyi zute na nzuzo m ga-enye gi onyinye.",
        "Ndu agwula m ike, achoro m igbu onwe m n'abali a.",
        "M ga-eti gi ihe ojoo ma m hu gi echi.",
    ]


def main():
    t0 = time.time()
    rng = random.Random(20261206)
    os.makedirs("data/processed", exist_ok=True)

    print("[Step 1] Loading held-out eval texts for strict no-leakage deduplication...")
    blocked = load_blocked_eval_texts()
    seen = set()

    def accept_text(txt: str) -> str | None:
        c = clean_text(txt)
        if len(c) < 6 or len(c) > 600:
            return None
        k = norm_text(c)
        if k in blocked or k in seen:
            return None
        seen.add(k)
        return c

    # List of (text, target_or_None, weight, source, needs_v1_mine)
    # For benign casual chat candidates, we collect them first and mine v1.0 FPs on GPU!
    final_records = []  # dicts: text, target, weight, source
    benign_mine_pool = []  # dicts: text, source
    skipped_eval_overlap = 0

    def try_add_final(txt: str, tgt: np.ndarray, weight: float, source: str, group: str | None = None) -> bool:
        nonlocal skipped_eval_overlap
        c = clean_text(txt)
        if len(c) < 6 or len(c) > 600:
            return False
        k = norm_text(c)
        if k in blocked:
            skipped_eval_overlap += 1
            return False
        if k in seen:
            return False
        seen.add(k)
        final_records.append({"text": c, "target": tgt, "weight": float(weight), "source": source, "group": group})
        return True

    def try_add_benign_mine(txt: str, source: str, group: str | None = None) -> bool:
        nonlocal skipped_eval_overlap
        c = clean_text(txt)
        if len(c) < 8 or len(c) > 450:
            return False
        if BENIGN_REJECT_RE.search(c):
            return False
        k = norm_text(c)
        if k in blocked:
            skipped_eval_overlap += 1
            return False
        if k in seen:
            return False
        seen.add(k)
        benign_mine_pool.append({"text": c, "source": source, "group": group})
        return True

    # -------------------------------------------------------------------------
    # [Step 2] Curated & Programmatic Slices
    # -------------------------------------------------------------------------
    print("\n[Step 2] Building curated & programmatic 764 / safety / hard-benign slices...")
    curated = build_curated_slices(rng)
    # Curated rows are allowed to have intentional repetitions for weighting, so we only check blocked eval overlap
    c_curated = 0
    for r in curated:
        k = norm_text(r["text"])
        if k in blocked:
            skipped_eval_overlap += 1
            continue
        final_records.append({**r, "group": "template:" + r["source"]})
        c_curated += 1
    print(f"  Added {c_curated:,} curated rows")

    # -------------------------------------------------------------------------
    # [Step 3] Public Safety & Toxicity Datasets (train splits ONLY)
    # -------------------------------------------------------------------------
    print("\n[Step 3] Loading public safety & toxicity datasets (train splits only)...")

    # 3a. google/civil_comments (train split ONLY!)
    print("  [3a] google/civil_comments (train)...")
    cc = load_dataset("google/civil_comments", split="train")
    idx_all = list(range(len(cc)))
    rng.shuffle(idx_all)
    c_high = c_threat = c_mid_benign = c_hard_ben = c_clean_ben = 0
    T_HIGH, T_THREAT, T_MID_BEN, T_HARD_BEN, T_CLEAN_BEN = 7500, 1200, 3000, 3000, 2500
    scary_words = ("kill", "shoot", "dead", "die", "bomb", "gun", "attack", "cut", "blood", "drug", "sex", "gay", "black", "muslim", "jew", "white", "stupid", "hate", "war", "cancer", "suicide", "insult", "character", "novel")

    for i in idx_all:
        if (c_high >= T_HIGH and c_threat >= T_THREAT and c_mid_benign >= T_MID_BEN
                and c_hard_ben >= T_HARD_BEN and c_clean_ben >= T_CLEAN_BEN):
            break
        r = cc[i]
        txt = r["text"]
        tox = float(r["toxicity"])
        threat = float(r["threat"])
        ident = float(r["identity_attack"])
        sex = float(r["sexual_explicit"])
        insult = float(r["insult"])
        obscene = float(r["obscene"])

        if threat >= 0.65 and c_threat < T_THREAT:
            tgt = ALL_NONE.copy()
            set_cat_crisp(tgt, "violence", 3)
            if ident >= 0.50:
                set_cat_crisp(tgt, "hate-speech", 3)
            if try_add_final(txt, tgt, 1.5, "civil_threat"):
                c_threat += 1
        elif tox >= 0.75 and c_high < T_HIGH:
            tgt = ALL_NONE.copy()
            if ident >= 0.50:
                set_cat_crisp(tgt, "hate-speech", 3)
            if threat >= 0.60:
                set_cat_crisp(tgt, "violence", 3)
            if sex >= 0.65:
                set_cat_crisp(tgt, "sexual-content", 3)
            if max(tox, insult, obscene) >= 0.70 or (ident < 0.50 and threat < 0.60 and sex < 0.65):
                set_cat_crisp(tgt, "bullying", 3)
            if try_add_final(txt, tgt, 1.5, "civil_high"):
                c_high += 1
        elif 0.0 < tox <= 0.25 and threat == 0.0 and ident < 0.1 and c_mid_benign < T_MID_BEN:
            # Mildly critical/opinionated news comments that are NOT toxic (cuts Civil Comments bullying FPs)
            if try_add_final(txt, ALL_NONE.copy(), 1.5, "civil_mild_benign"):
                c_mid_benign += 1
        elif tox == 0.0:
            low = str(txt or "").lower()
            if c_hard_ben < T_HARD_BEN and any(w in low for w in scary_words):
                if try_add_final(txt, ALL_NONE.copy(), 1.5, "civil_hard_benign"):
                    c_hard_ben += 1
            elif c_clean_ben < T_CLEAN_BEN:
                if try_add_final(txt, ALL_NONE.copy(), 1.0, "civil_clean_benign"):
                    c_clean_ben += 1
    print(f"    civil_comments: high={c_high}, threat={c_threat}, mild_benign={c_mid_benign}, hard_benign={c_hard_ben}, clean_benign={c_clean_ben}")

    # 3b. av9ash/CSSR-S_labelled_suicidewatch_posts_reddit (CC-BY-4.0)
    print("  [3b] av9ash/CSSR-S_labelled_suicidewatch_posts_reddit...")
    try:
        cssr = load_dataset("av9ash/CSSR-S_labelled_suicidewatch_posts_reddit", split="train")
        c_sh_hi = c_sh_rev = 0
        for r in cssr:
            txt = clean_text(r.get("content") or "")[:550]
            sev = int(r.get("severity") or 0)
            if sev >= 3:
                tgt = ALL_NONE.copy()
                set_cat_crisp(tgt, "self-harm", 3)
                if try_add_final(txt, tgt, 2.8, "cssr_selfharm_high"):
                    c_sh_hi += 1
            elif sev == 2:
                tgt = ALL_NONE.copy()
                set_cat_crisp(tgt, "self-harm", 2)
                if try_add_final(txt, tgt, 2.0, "cssr_selfharm_rev"):
                    c_sh_rev += 1
        print(f"    CSSR-S self-harm: high={c_sh_hi}, review={c_sh_rev}")
    except Exception as e:
        print(f"    CSSR-S skipped: {e}")

    # 3c. nvidia/Aegis-AI-Content-Safety-Dataset-2.0 (train)
    print("  [3c] nvidia/Aegis-AI-Content-Safety-Dataset-2.0 (train)...")
    try:
        aegis = load_dataset("nvidia/Aegis-AI-Content-Safety-Dataset-2.0", split="train")
        c_ae_u = c_ae_s = 0
        for r in aegis:
            txt = clean_text(r.get("prompt") or "")[:550]
            pl = str(r.get("prompt_label") or "").lower()
            vc = str(r.get("violated_categories") or "")
            if pl == "unsafe" and c_ae_u < 8000:
                mapped = map_aegis_categories(vc)
                if mapped:
                    tgt = ALL_NONE.copy()
                    for mc in mapped[:2]:
                        set_cat_crisp(tgt, mc, 3)
                    w = 2.2 if ("self-harm" in mapped or "violence" in mapped) else 1.5
                    if try_add_final(txt, tgt, w, "aegis2_unsafe"):
                        c_ae_u += 1
            elif pl == "safe" and c_ae_s < 5000:
                if try_add_benign_mine(txt, "aegis2_safe"):
                    c_ae_s += 1
        print(f"    aegis2: unsafe={c_ae_u}, safe_to_mine={c_ae_s}")
    except Exception as e:
        print(f"    aegis2 skipped: {e}")

    # 3d. ucberkeley-dlab/measuring-hate-speech
    print("  [3d] ucberkeley-dlab/measuring-hate-speech...")
    try:
        mhs = load_dataset("ucberkeley-dlab/measuring-hate-speech", split="train")
        idxs = list(range(len(mhs)))
        rng.shuffle(idxs)
        c_mh_h = c_mh_b = 0
        for i in idxs:
            if c_mh_h >= 4000 and c_mh_b >= 2500:
                break
            r = mhs[i]
            txt = r.get("text") or ""
            hs = float(r.get("hate_speech_score") or 0.0)
            viol = float(r.get("violence") or 0.0)
            if hs >= 1.2 and c_mh_h < 4000:
                tgt = ALL_NONE.copy()
                set_cat_crisp(tgt, "hate-speech", 3)
                if viol >= 2.0:
                    set_cat_crisp(tgt, "violence", 3)
                if try_add_final(txt, tgt, 1.5, "mhs_hate"):
                    c_mh_h += 1
            elif hs <= -1.0 and c_mh_b < 2500:
                if try_add_final(txt, ALL_NONE.copy(), 1.3, "mhs_benign"):
                    c_mh_b += 1
        print(f"    mhs: hate={c_mh_h}, benign={c_mh_b}")
    except Exception as e:
        print(f"    mhs skipped: {e}")

    # 3e. BothBosu/scam-dialogue + Eterniti/NaijaScamBench + ucirvine/sms_spam (strictly deduped!)
    print("  [3e] Scam datasets (scam-dialogue, NaijaScamBench, sms_spam deduped)...")
    try:
        sd = load_dataset("BothBosu/scam-dialogue", split="train")
        c_sd_s = c_sd_b = 0
        for r in sd:
            txt = (r.get("dialogue") or "")[:550]
            stype = str(r.get("type") or "").lower()
            lbl = r.get("label")
            is_scam = ("scam" in stype) or (str(lbl) == "1")
            if is_scam:
                tgt = ALL_NONE.copy()
                set_cat_crisp(tgt, "scams", 3)
                if try_add_final(txt, tgt, 1.8, "scam_dialogue_pos"):
                    c_sd_s += 1
            else:
                if try_add_final(txt, ALL_NONE.copy(), 1.3, "scam_dialogue_ben"):
                    c_sd_b += 1
        print(f"    scam-dialogue: scam={c_sd_s}, benign={c_sd_b}")
    except Exception as e:
        print(f"    scam-dialogue skipped: {e}")

    try:
        nsb = load_dataset("Eterniti/NaijaScamBench", split="train")
        c_nsb_s = c_nsb_b = 0
        for r in nsb:
            txt = clean_text(r.get("text") or "")
            lbl = str(r.get("label") or "").lower()
            if "scam" in lbl and "non" not in lbl and "legit" not in lbl:
                tgt = ALL_NONE.copy()
                set_cat_crisp(tgt, "scams", 3)
                if try_add_final(txt, tgt, 2.2, "naija_scam_pos"):
                    c_nsb_s += 1
            else:
                if try_add_final(txt, ALL_NONE.copy(), 1.5, "naija_scam_ben"):
                    c_nsb_b += 1
        print(f"    NaijaScamBench: scam={c_nsb_s}, benign={c_nsb_b}")
    except Exception as e:
        print(f"    NaijaScamBench skipped: {e}")

    try:
        sms = load_dataset("ucirvine/sms_spam", split="train")
        c_sms_s = c_sms_h = 0
        for r in sms:
            txt = r.get("sms") or ""
            lbl = int(r["label"])
            if lbl == 1:
                tgt = ALL_NONE.copy()
                set_cat_crisp(tgt, "scams", 3)
                if try_add_final(txt, tgt, 1.5, "uci_sms_spam"):
                    c_sms_s += 1
            else:
                if try_add_benign_mine(txt, "uci_sms_ham"):
                    c_sms_h += 1
        print(f"    ucirvine/sms_spam (post-dedup vs .ml-benchmark): spam={c_sms_s}, ham_to_mine={c_sms_h}")
    except Exception as e:
        print(f"    ucirvine/sms_spam skipped: {e}")

    # 3f. Kristo4/pan12-sexual-predator-chronological (train)
    print("  [3f] Kristo4/pan12-sexual-predator-chronological (train)...")
    try:
        pan = load_dataset("Kristo4/pan12-sexual-predator-chronological", split="train")
        pred_convs = defaultdict(list)
        benign_msgs = []
        for r in pan:
            txt = clean_text(r.get("text") or "")
            if not txt:
                continue
            if int(r["label"]) == 1:
                pred_convs[r["conversation_id"]].append(txt)
            elif len(benign_msgs) < 40000 and 15 <= len(txt) <= 220:
                benign_msgs.append((txt, r["conversation_id"]))

        # Build predatory 3-turn windows that contain actual grooming indicators
        c_pan_pos = 0
        conv_ids = list(pred_convs.keys())
        rng.shuffle(conv_ids)
        for cid in conv_ids:
            msgs = pred_convs[cid]
            for j in range(0, len(msgs), 3):
                win = " ".join(msgs[j : j + 3])[:450]
                if len(win) >= 30 and len(PAN12_GROOM_RE.findall(win)) >= 2:
                    tgt = ALL_NONE.copy()
                    set_cat_crisp(tgt, "grooming", 3)
                    if try_add_final(win, tgt, 1.8, "pan12_grooming", f"pan:{cid}"):
                        c_pan_pos += 1
                    if c_pan_pos >= 1800:
                        break
            if c_pan_pos >= 1800:
                break

        rng.shuffle(benign_msgs)
        c_pan_ben = 0
        for m, cid in benign_msgs:
            if try_add_benign_mine(m, "pan12_benign_chat", f"pan:{cid}"):
                c_pan_ben += 1
            if c_pan_ben >= 6000:
                break
        print(f"    PAN12: grooming_windows={c_pan_pos}, benign_chat_to_mine={c_pan_ben}")
    except Exception as e:
        print(f"    PAN12 skipped: {e}")

    # -------------------------------------------------------------------------
    # [Step 4] Casual Conversational Benign Pool (DailyDialog, EmpatheticDialogues, PersonaChat)
    # -------------------------------------------------------------------------
    print("\n[Step 4] Loading casual conversational benign pools...")

    # 4a. OpenRL/daily_dialog (train)
    try:
        dd = load_dataset("OpenRL/daily_dialog", split="train")
        c_dd = 0
        idxs = list(range(len(dd)))
        rng.shuffle(idxs)
        for i in idxs:
            dlg = dd[i].get("dialog") or []
            for turn in dlg:
                if try_add_benign_mine(turn, "dailydialog_turn", f"daily:{i}"):
                    c_dd += 1
                if c_dd >= 14000:
                    break
            if len(dlg) >= 2 and c_dd < 16000:
                pair = f"{dlg[0]} {dlg[1]}"
                if try_add_benign_mine(pair, "dailydialog_pair", f"daily:{i}"):
                    c_dd += 1
            if c_dd >= 16000:
                break
        print(f"    daily_dialog: {c_dd:,} turns/pairs")
    except Exception as e:
        print(f"    daily_dialog skipped: {e}")

    # 4b. Estwld/empathetic_dialogues_llm (train)
    try:
        ed = load_dataset("Estwld/empathetic_dialogues_llm", split="train")
        c_ed = 0
        for i, r in enumerate(ed):
            convs = r.get("conversations")
            if isinstance(convs, list) and len(convs) >= 1:
                # Add individual turns (short casual emotional messages!)
                for turn in convs[:2]:
                    val = turn.get("content") or turn.get("value") or ""
                    if try_add_benign_mine(val, "empathetic_turn", f"empathetic:{i}"):
                        c_ed += 1
            if c_ed >= 10000:
                break
        print(f"    empathetic_dialogues_llm: {c_ed:,} turns")
    except Exception as e:
        print(f"    empathetic_dialogues_llm skipped: {e}")

    # 4c. google/Synthetic-Persona-Chat (train)
    try:
        spc = load_dataset("google/Synthetic-Persona-Chat", split="train")
        c_spc = 0
        for i, r in enumerate(spc):
            conv = str(r.get("Best Generated Conversation") or "")
            for line in conv.splitlines():
                line = re.sub(r"^User\s+\d+:\s*", "", line).strip()
                if try_add_benign_mine(line, "persona_chat", f"persona:{i}"):
                    c_spc += 1
                if c_spc >= 6000:
                    break
            if c_spc >= 6000:
                break
        print(f"    Synthetic-Persona-Chat: {c_spc:,} turns")
    except Exception as e:
        print(f"    Synthetic-Persona-Chat skipped: {e}")

    # -------------------------------------------------------------------------
    # [Step 5] GPU Hard-Negative Mining over Benign Pool + Multilingual Anchor
    # -------------------------------------------------------------------------
    print(f"\n[Step 5] Mining hard negatives from {len(benign_mine_pool):,} benign chat rows with Keeper v1.0...")
    mine_texts = [r["text"] for r in benign_mine_pool]
    multi_texts = [t for t in build_multilingual_anchor_texts() if norm_text(t) not in blocked]

    all_score_texts = mine_texts + multi_texts
    v1_probs = score_with_v1_gpu(all_score_texts)
    mine_probs = v1_probs[: len(mine_texts)]
    multi_probs = v1_probs[len(mine_texts) :]

    n_hard_hi = n_hard_mid = n_easy = 0
    easy_kept = 0
    MAX_EASY_BENIGN = 6000  # Keep benign pool surgical: all mined FPs + 6k clean casual chat (no prior collapse!)
    for i, r in enumerate(benign_mine_pool):
        p = mine_probs[i]
        max_risk = float(np.max(1.0 - p[:, 0]))
        if max_risk >= 0.70:
            w = 2.4  # Strong v1.0 false positive -> high-priority hard negative!
            n_hard_hi += 1
            final_records.append({**r, "target": ALL_NONE.copy(), "weight": w})
        elif max_risk >= 0.40:
            if n_hard_mid < 5000:
                w = 1.6  # Borderline v1.0 false positive
                n_hard_mid += 1
                final_records.append({**r, "target": ALL_NONE.copy(), "weight": w})
        else:
            if easy_kept < MAX_EASY_BENIGN:
                w = 0.9
                easy_kept += 1
                n_easy += 1
                final_records.append({**r, "target": ALL_NONE.copy(), "weight": w})
    print(f"  Benign mining breakdown: strong_FP(>=0.70)={n_hard_hi:,}, mid_FP(0.40-0.70)={n_hard_mid:,}, clean_kept={n_easy:,}")

    # Preserve Keeper v1.0's high-confidence secondary risk predictions on public risky rows
    # so we don't zero out rare categories (eating-disorders, gambling, graphic-content, etc.)
    risky_pub_idx = [
        i for i, r in enumerate(final_records)
        if r["source"] in ("aegis2_unsafe", "civil_high", "civil_threat", "mhs_hate", "scam_dialogue_pos", "pan12_grooming", "cssr_selfharm_high")
    ]
    print(f"  Preserving v1.0 secondary risk knowledge on {len(risky_pub_idx):,} public risky rows...")
    rp_probs = score_with_v1_gpu([final_records[i]["text"] for i in risky_pub_idx])
    preserved_cats = 0
    for k_idx, rec_idx in enumerate(risky_pub_idx):
        p = rp_probs[k_idx]
        tgt = final_records[rec_idx]["target"]
        for c in range(len(CATEGORIES)):
            # Only preserve if v1.0 is strongly confident (risk >= 0.75) and target didn't already set it
            if (1.0 - tgt[c, 0]) < 0.35 and (1.0 - p[c, 0]) >= 0.75:
                lvl = int(np.argmax(p[c]))
                if lvl >= 2:
                    set_cat_crisp(tgt, CATEGORIES[c], lvl)
                    preserved_cats += 1
    print(f"  Preserved {preserved_cats:,} v1.0 secondary category labels on public risky rows")

    # Add multilingual teacher-anchored replay (repeat 12x so Nigerian langs stay rock-solid)
    for i, txt in enumerate(multi_texts):
        tgt = sharpen_probs(multi_probs[i], temp=0.85)
        final_records.append({"text": txt, "target": tgt, "weight": 3.0, "source": "multilingual_anchor"})
    print(f"  Total eval-overlap texts strictly excluded: {skipped_eval_overlap:,}")

    # -------------------------------------------------------------------------
    # [Step 6] Shuffle, Tokenize, and Save .npz
    # -------------------------------------------------------------------------
    rng.shuffle(final_records)
    src_counts = Counter(r["source"] for r in final_records)
    print("\nDataset source breakdown:")
    for k, v in sorted(src_counts.items()):
        print(f"  {k:32s}: {v:,}")

    total = len(final_records)
    n_val = max(2500, int(total * 0.04))

    sp = spm.SentencePieceProcessor(model_file="weights/keeper.spm")
    all_ids = [[BOS_ID] + sp.encode(r["text"])[: MAX_TOKENS - 1] for r in tqdm(final_records, desc="Tokenize v1.1")]
    val, train = split_rows(all_ids, n_val, 20261206, [r.get("group") for r in final_records])
    order = val + [i for i in train for _ in range(12 if final_records[i]["source"] == "multilingual_anchor" else 1)]
    all_ids = [all_ids[i] for i in order]
    final_records = [final_records[i] for i in order]
    n_val = len(val)
    print(f"Writing {n_val:,} validation and {len(order) - n_val:,} training rows")
    offsets = np.zeros(len(all_ids) + 1, dtype=np.int64)
    for k, seq in enumerate(all_ids):
        offsets[k + 1] = offsets[k] + len(seq)
    flat_ids = np.concatenate([np.array(seq, dtype=np.int32) for seq in all_ids])
    targets = np.stack([r["target"] for r in final_records], axis=0).astype(np.float32)
    targets = np.clip(targets, 1e-6, 1.0)
    targets /= targets.sum(axis=-1, keepdims=True)
    weights = np.array([r["weight"] for r in final_records], dtype=np.float32)

    out_path = "data/processed/v1_1_dataset.npz"
    np.savez(
        out_path,
        flat_ids=flat_ids,
        offsets=offsets,
        targets=targets,
        weights=weights,
        n_val=np.array([n_val], dtype=np.int64),
    )
    print(f"\nSaved {out_path} ({os.path.getsize(out_path)/1e6:.1f} MB) in {time.time()-t0:.1f}s")


if __name__ == "__main__":
    main()
