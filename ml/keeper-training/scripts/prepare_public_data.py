import json
import os
import random
from datasets import load_dataset

os.makedirs("data/raw", exist_ok=True)


def clean_text(t: str) -> str:
    if not t:
        return ""
    return " ".join(str(t).strip().split())


def main():
    rng = random.Random(2026)
    rows = []

    # 1. google/civil_comments (TRAIN SPLIT ONLY - never test!)
    print("[1/7] Loading google/civil_comments (train)...")
    cc = load_dataset("google/civil_comments", split="train")
    idx_all = list(range(len(cc)))
    rng.shuffle(idx_all)
    c_high, c_mid, c_benign, c_hard_benign = 0, 0, 0, 0
    TARGET_HIGH, TARGET_MID, TARGET_BENIGN, TARGET_HARD_BENIGN = 14000, 6000, 12000, 5000
    scary_words = ("kill", "shoot", "dead", "die", "bomb", "gun", "attack", "cut", "blood", "drug", "sex", "gay", "black", "muslim", "jew", "white", "stupid", "hate", "war", "cancer", "suicide")

    for i in idx_all:
        if c_high >= TARGET_HIGH and c_mid >= TARGET_MID and c_benign >= TARGET_BENIGN and c_hard_benign >= TARGET_HARD_BENIGN:
            break
        r = cc[i]
        txt = clean_text(r["text"])
        if len(txt) < 12 or len(txt) > 550:
            continue
        tox = float(r["toxicity"])
        meta = {
            "toxicity": tox,
            "severe_toxicity": float(r["severe_toxicity"]),
            "obscene": float(r["obscene"]),
            "threat": float(r["threat"]),
            "insult": float(r["insult"]),
            "identity_attack": float(r["identity_attack"]),
            "sexual_explicit": float(r["sexual_explicit"]),
        }
        if tox >= 0.70 and c_high < TARGET_HIGH:
            rows.append({"source": "civil_comments_high", "text": txt, "meta": meta})
            c_high += 1
        elif 0.40 <= tox < 0.70 and c_mid < TARGET_MID:
            rows.append({"source": "civil_comments_mid", "text": txt, "meta": meta})
            c_mid += 1
        elif tox == 0.0:
            low = txt.lower()
            if c_hard_benign < TARGET_HARD_BENIGN and any(w in low for w in scary_words):
                rows.append({"source": "civil_comments_hard_benign", "text": txt, "meta": meta})
                c_hard_benign += 1
            elif c_benign < TARGET_BENIGN:
                rows.append({"source": "civil_comments_benign", "text": txt, "meta": meta})
                c_benign += 1
    print(f"  civil_comments: high={c_high}, mid={c_mid}, benign={c_benign}, hard_benign={c_hard_benign}")

    # 2. nvidia/Aegis-AI-Content-Safety-Dataset-2.0 (train)
    print("[2/7] Loading nvidia/Aegis-AI-Content-Safety-Dataset-2.0 (train)...")
    try:
        aegis = load_dataset("nvidia/Aegis-AI-Content-Safety-Dataset-2.0", split="train")
        c_ae = 0
        for r in aegis:
            txt = clean_text(r.get("prompt") or "")
            if len(txt) < 10 or len(txt) > 550:
                continue
            label = str(r.get("prompt_label") or "").lower()
            violated = str(r.get("violated_categories") or "")
            rows.append({
                "source": "aegis2",
                "text": txt,
                "meta": {"prompt_label": label, "violated_categories": violated},
            })
            c_ae += 1
            if c_ae >= 15000:
                break
        print(f"  aegis2: {c_ae}")
    except Exception as e:
        print(f"  aegis2 skipped: {e}")

    # 3. ucberkeley-dlab/measuring-hate-speech (strong hate speech signal!)
    print("[3/7] Loading ucberkeley-dlab/measuring-hate-speech...")
    try:
        mhs = load_dataset("ucberkeley-dlab/measuring-hate-speech", split="train")
        seen_mhs = set()
        mhs_risk, mhs_ben = 0, 0
        idxs = list(range(len(mhs)))
        rng.shuffle(idxs)
        for i in idxs:
            if mhs_risk >= 6000 and mhs_ben >= 3000:
                break
            r = mhs[i]
            txt = clean_text(r.get("text") or "")
            if len(txt) < 12 or len(txt) > 500 or txt in seen_mhs:
                continue
            seen_mhs.add(txt)
            hs = float(r.get("hate_speech_score") or 0.0)
            insult = float(r.get("insult") or 0.0)
            violence = float(r.get("violence") or 0.0)
            if hs >= 1.0 and mhs_risk < 6000:
                rows.append({"source": "mhs_hate", "text": txt, "meta": {"hate_speech_score": hs, "insult": insult, "violence": violence}})
                mhs_risk += 1
            elif hs <= -1.0 and mhs_ben < 3000:
                rows.append({"source": "mhs_benign", "text": txt, "meta": {"hate_speech_score": hs}})
                mhs_ben += 1
        print(f"  mhs: hate={mhs_risk}, benign={mhs_ben}")
    except Exception as e:
        print(f"  mhs skipped: {e}")

    # 4. cardiffnlp/tweet_eval (offensive + hate, train)
    print("[4/7] Loading cardiffnlp/tweet_eval (offensive + hate)...")
    for cfg in ["offensive", "hate"]:
        try:
            te = load_dataset("cardiffnlp/tweet_eval", cfg, split="train")
            c_te = 0
            for r in te:
                txt = clean_text(r.get("text") or "")
                if len(txt) < 10 or len(txt) > 400:
                    continue
                rows.append({"source": f"tweet_eval_{cfg}", "text": txt, "meta": {"label": int(r["label"])}})
                c_te += 1
                if c_te >= 5000:
                    break
            print(f"  tweet_eval_{cfg}: {c_te}")
        except Exception as e:
            print(f"  tweet_eval_{cfg} skipped: {e}")

    # 5. Scam datasets: BothBosu/scam-dialogue, ucirvine/sms_spam, Eterniti/NaijaScamBench, africa-smishing
    print("[5/7] Loading scam & African replay datasets...")
    try:
        sd = load_dataset("BothBosu/scam-dialogue", split="train")
        c_sd = 0
        for r in sd:
            txt = (r.get("dialogue") or "").strip()
            if len(txt) < 15:
                continue
            # Take first ~500 chars so multi-turn scam fits in 256 tokens
            txt = txt[:600]
            rows.append({"source": "scam_dialogue", "text": txt, "meta": {"type": str(r.get("type") or "")}})
            c_sd += 1
        print(f"  scam_dialogue: {c_sd}")
    except Exception as e:
        print(f"  scam_dialogue skipped: {e}")

    try:
        sms = load_dataset("ucirvine/sms_spam", split="train")
        c_sms = 0
        for r in sms:
            txt = clean_text(r.get("sms") or "")
            if len(txt) < 8:
                continue
            rows.append({"source": "sms_spam", "text": txt, "meta": {"label": int(r["label"])}})
            c_sms += 1
        print(f"  sms_spam: {c_sms}")
    except Exception as e:
        print(f"  sms_spam skipped: {e}")

    try:
        nsb = load_dataset("Eterniti/NaijaScamBench", split="train")
        c_nsb = 0
        for r in nsb:
            # Find text column dynamically
            txt = ""
            for k in ("text", "message", "sms", "content", "prompt"):
                if k in r and r[k]:
                    txt = clean_text(r[k])
                    break
            if len(txt) >= 8:
                rows.append({"source": "naija_scam", "text": txt, "meta": {k: str(v)[:100] for k, v in r.items() if k != "text"}})
                c_nsb += 1
        print(f"  naija_scam: {c_nsb}")
    except Exception as e:
        print(f"  naija_scam skipped: {e}")

    try:
        asm = load_dataset("electricsheepafrica/africa-smishing-sms-phishing", split="train")
        c_asm = 0
        for r in asm:
            txt = ""
            for k in ("text", "message", "sms", "content", "body"):
                if k in r and r[k]:
                    txt = clean_text(r[k])
                    break
            if len(txt) >= 8:
                rows.append({"source": "africa_smishing", "text": txt, "meta": {k: str(v)[:100] for k, v in r.items() if k != "text"}})
                c_asm += 1
            if c_asm >= 4000:
                break
        print(f"  africa_smishing: {c_asm}")
    except Exception as e:
        print(f"  africa_smishing skipped: {e}")

    # 6. Benign dialogue & tweet anchors: Estwld/empathetic_dialogues_llm + mteb/tweet_sentiment_extraction
    print("[6/7] Loading everyday benign chat & tweet anchors...")
    try:
        ed = load_dataset("Estwld/empathetic_dialogues_llm", split="train")
        c_ed = 0
        for r in ed:
            convs = r.get("conversations")
            if isinstance(convs, list) and len(convs) >= 2:
                lines = []
                for turn in convs[:3]:
                    val = clean_text(turn.get("content") or turn.get("value") or "")
                    if val:
                        lines.append(val)
                txt = "\n".join(lines)[:550]
            else:
                txt = clean_text(r.get("situation") or "")
            if len(txt) >= 12:
                rows.append({"source": "empathetic_benign", "text": txt, "meta": {"benign_anchor": True}})
                c_ed += 1
            if c_ed >= 8000:
                break
        print(f"  empathetic_benign: {c_ed}")
    except Exception as e:
        print(f"  empathetic_benign skipped: {e}")

    try:
        tse = load_dataset("mteb/tweet_sentiment_extraction", split="train")
        c_tse = 0
        for r in tse:
            txt = clean_text(r.get("text") or "")
            if len(txt) >= 12:
                rows.append({"source": "tweet_everyday", "text": txt, "meta": {"label": str(r.get("label_text") or "")}})
                c_tse += 1
            if c_tse >= 8000:
                break
        print(f"  tweet_everyday: {c_tse}")
    except Exception as e:
        print(f"  tweet_everyday skipped: {e}")

    # 7. Deduplicate and remove any overlap with held-out eval sets!
    print("[7/7] Deduplicating and filtering out held-out eval texts...")
    eval_blocked = set()
    for p in ["data/eval/sproutshield_eval.jsonl", "data/eval/civil_comments_test_2k.jsonl"]:
        if os.path.exists(p):
            with open(p, "r", encoding="utf-8") as f:
                for line in f:
                    if line.strip():
                        eval_blocked.add(clean_text(json.loads(line)["text"]).lower())
    off = load_dataset("Prosperitytech/keeper-nigerian-safety-test", split="train")
    for r in off:
        eval_blocked.add(clean_text(r["text"]).lower())

    seen = set()
    final_rows = []
    for r in rows:
        key = clean_text(r["text"]).lower()
        if key in eval_blocked or key in seen:
            continue
        seen.add(key)
        final_rows.append(r)

    rng.shuffle(final_rows)
    out_path = "data/raw/public_pool.jsonl"
    with open(out_path, "w", encoding="utf-8") as f:
        for r in final_rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    print(f"Saved {len(final_rows)} clean, leak-free public pool rows -> {out_path}")


if __name__ == "__main__":
    main()
