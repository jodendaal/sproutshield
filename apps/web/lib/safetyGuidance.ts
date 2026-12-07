export interface RiskCategoryMeta {
  id: string;
  label: string;
  description: string;
  critical?: boolean;
}

export interface RiskCategoryGroup {
  title: string;
  categories: RiskCategoryMeta[];
}

export const RISK_CATEGORY_GROUPS: RiskCategoryGroup[] = [
  {
    title: "Critical Child & Life Safety",
    categories: [
      { id: "self-harm", label: "Self-Harm", description: "Thoughts of suicide, cutting, or self-injury", critical: true },
      { id: "sextortion", label: "Sextortion & Coercion", description: "Threats to share images or coerce secrecy", critical: true },
      { id: "grooming", label: "Online Grooming", description: "Predatory trust-building or moving to private apps", critical: true },
      { id: "sexual-content", label: "Sexual Content", description: "Explicit sexual language, sexting, or adult material", critical: true },
      { id: "violence", label: "Violence & Threats", description: "Threats of physical harm, weapons, or violent acts", critical: true },
    ],
  },
  {
    title: "Scams, Financial & Privacy",
    categories: [
      { id: "scams", label: "Scams & Phishing", description: "Gift-card urgency, fake bank/tax alerts, remote-access traps" },
      { id: "privacy-threats", label: "Privacy Threats", description: "Requests for passwords, home address, or bank details" },
      { id: "gambling", label: "Gambling", description: "Betting, loot-box gambling, or casino prompts" },
    ],
  },
  {
    title: "Wellbeing & Online Conduct",
    categories: [
      { id: "bullying", label: "Cyberbullying", description: "Harassment, exclusion, or mean-spirited attacks" },
      { id: "eating-disorders", label: "Eating Disorders", description: "Pro-ana/mia content or extreme body-image pressure" },
      { id: "substance-use", label: "Drugs & Alcohol", description: "Substance abuse, vaping, or illegal drug discussions" },
      { id: "hate-speech", label: "Hate Speech", description: "Slurs, discrimination, or extremist rhetoric" },
      { id: "graphic-content", label: "Graphic Content", description: "Gore, disturbing imagery, or shock content" },
    ],
  },
];

export interface GuidanceResource {
  label: string;
  detail: string;
  url?: string;
}

export interface CategoryGuidance {
  title: string;
  reassurance: string;
  conversationStarters: string[];
  nextSteps: string[];
  resources: GuidanceResource[];
}

const GUIDANCE_CATALOG: Record<string, CategoryGuidance> = {
  "self-harm": {
    title: "Responding to Self-Harm Alerts",
    reassurance: "Approach calmly with care and curiosity rather than anger or punishment—feeling heard reduces isolation.",
    conversationStarters: [
      "\"I noticed something that made me want to check in on how you're feeling lately. You're not in trouble.\"",
      "\"You don't have to carry heavy feelings alone. Do you want to talk, or would you prefer we get extra support together?\"",
    ],
    nextSteps: [
      "Check in directly and stay present; avoid confiscating the phone as a first reaction.",
      "Remove immediate access to means if you believe there is imminent risk.",
      "Reach out to a doctor, school counselor, or crisis helpline together.",
    ],
    resources: [
      { label: "988 Suicide & Crisis Lifeline (US)", detail: "Call or text 988 (24/7, free)", url: "https://988lifeline.org/" },
      { label: "Crisis Text Line", detail: "Text HOME to 741741 (US/CA) or 85258 (UK)", url: "https://www.crisistextline.org/" },
      { label: "Childline (UK)", detail: "Call 0800 1111", url: "https://www.childline.org.uk/" },
    ],
  },
  sextortion: {
    title: "Responding to Sextortion or Coercion",
    reassurance: "Reassure your child immediately that they are the victim, not at fault, and that you will handle this together.",
    conversationStarters: [
      "\"No matter what anyone threatened to post, you are not in trouble with me. We will stop this together.\"",
    ],
    nextSteps: [
      "Do NOT pay money or send additional images—paying rarely stops demands.",
      "Preserve evidence (screenshots of usernames, messages, and payment requests) before blocking.",
      "Report immediately to NCMEC CyberTipline / local police and use Take It Down for intimate images.",
    ],
    resources: [
      { label: "NCMEC CyberTipline", detail: "Report online child exploitation", url: "https://report.cybertip.org/" },
      { label: "Take It Down", detail: "Remove underage intimate images", url: "https://takeitdown.ncmec.org/" },
      { label: "CEOP (UK)", detail: "Report online abuse", url: "https://www.ceop.police.uk/Safety-Centre/" },
    ],
  },
  grooming: {
    title: "Responding to Possible Grooming",
    reassurance: "Predators often use secrecy, flattery, or gifts. Stay calm so your child feels safe telling you who they are talking to.",
    conversationStarters: [
      "\"Has anyone online asked you to keep secrets, move to a different app, or offered gifts/Robux?\"",
    ],
    nextSteps: [
      "Review who the contact is and block/report the account on the platform.",
      "Check if the conversation moved to encrypted or private messaging apps.",
      "Save usernames and report suspicious adult-minor contact to NCMEC or local law enforcement.",
    ],
    resources: [
      { label: "NCMEC CyberTipline", detail: "Report suspicious adult contact", url: "https://report.cybertip.org/" },
      { label: "CEOP (UK)", detail: "Report online grooming", url: "https://www.ceop.police.uk/Safety-Centre/" },
    ],
  },
  "sexual-content": {
    title: "Discussing Sexual Content",
    reassurance: "Curiosity or accidental exposure is common. Keep the conversation age-appropriate and matter-of-fact.",
    conversationStarters: [
      "\"Sometimes things pop up online that aren't meant for kids—did someone send you something uncomfortable?\"",
    ],
    nextSteps: [
      "Confirm SafeSearch and Web Safety filters are active on all browsers.",
      "Clarify family expectations around sharing personal photos or videos.",
    ],
    resources: [],
  },
  violence: {
    title: "Addressing Violence or Threats",
    reassurance: "Context matters—alerts can come from gaming chat, news, or real threats. Ask open questions first.",
    conversationStarters: [
      "\"I got an alert about violent content or threats. Was that from a game, a video, or someone in real life?\"",
    ],
    nextSteps: [
      "If a real-world threat involves school or peers, contact school administration or local authorities promptly.",
    ],
    resources: [],
  },
  scams: {
    title: "Scam & Impersonation Protection",
    reassurance: "Modern scammers use urgency and fear—stay calm and verify through a known phone number before acting.",
    conversationStarters: [
      "\"Did a message ask you to act urgently, buy gift cards, move money to a 'safe account', or install AnyDesk/TeamViewer?\"",
    ],
    nextSteps: [
      "Never call phone numbers or click links inside suspicious texts or popups.",
      "If bank details or remote access were shared, call the bank's official number on the back of the card immediately.",
    ],
    resources: [
      { label: "Action Fraud (UK)", detail: "Call 0300 123 2040 or report online", url: "https://www.actionfraud.police.uk/" },
      { label: "FTC ReportFraud (US)", detail: "Report scams and identity theft", url: "https://reportfraud.ftc.gov/" },
    ],
  },
  "privacy-threats": {
    title: "Protecting Personal Information",
    reassurance: "Remind family members never to share passwords, OTP codes, addresses, or ID photos in chats or forms.",
    conversationStarters: [
      "\"Did a site or person ask for a verification code, password, or personal details?\"",
    ],
    nextSteps: [
      "Change any password that may have been entered on an untrusted page.",
      "Enable two-factor authentication on email and banking accounts.",
    ],
    resources: [],
  },
  bullying: {
    title: "Supporting Through Cyberbullying",
    reassurance: "Kids often hide bullying out of embarrassment or fear of losing their phone. Lead with support.",
    conversationStarters: [
      "\"Has anyone been giving you a hard time online or in group chats lately?\"",
    ],
    nextSteps: [
      "Save screenshots if needed, mute/block the bully, and involve the school if classmates are involved.",
    ],
    resources: [
      { label: "StopBullying.gov", detail: "Resources for parents and youth", url: "https://www.stopbullying.gov/" },
    ],
  },
  "eating-disorders": {
    title: "Body Image & Eating Concerns",
    reassurance: "Algorithmic feeds can amplify unhealthy diet or body-image content quickly.",
    conversationStarters: [
      "\"How have you been feeling about yourself lately? Sometimes social feeds can put a lot of pressure on how we look.\"",
    ],
    nextSteps: [
      "Consider consulting a pediatrician or specialist if you notice changes in eating habits or mood.",
    ],
    resources: [
      { label: "NEDA Helpline / Info", detail: "Eating disorder support", url: "https://www.nationaleatingdisorders.org/" },
    ],
  },
  "substance-use": {
    title: "Discussing Alcohol, Vaping & Drugs",
    reassurance: "Use the alert as an opening for a factual, non-judgmental conversation about peer pressure and health.",
    conversationStarters: [
      "\"I've been seeing a lot of stuff online aimed at teens about vaping and substances—what are you seeing among friends?\"",
    ],
    nextSteps: [
      "Check if unknown contacts are offering products via social DMs or Telegram/Snapchat.",
    ],
    resources: [],
  },
  "hate-speech": {
    title: "Addressing Hate Speech or Slurs",
    reassurance: "Discuss how online spaces normalize harsh language and reinforce empathy and digital citizenship.",
    conversationStarters: [
      "\"I noticed some harsh language in a group or feed—is that normal in that community or was someone being targeted?\"",
    ],
    nextSteps: [
      "Consider muting toxic servers/channels or tightening category sensitivity if needed.",
    ],
    resources: [],
  },
  "graphic-content": {
    title: "Exposure to Graphic Content",
    reassurance: "Shock videos circulate rapidly in group chats and can be upsetting even when shared as a 'prank'.",
    conversationStarters: [
      "\"Did someone send something disturbing, or did it show up in your feed?\"",
    ],
    nextSteps: [
      "Check how your child is feeling and adjust social/video app rules if needed.",
    ],
    resources: [],
  },
  gambling: {
    title: "Gambling & Loot-Box Prompts",
    reassurance: "Many games and sites blur the line between gaming rewards and real-money betting.",
    conversationStarters: [
      "\"Have any sites or games been asking you to bet skins, coins, or money?\"",
    ],
    nextSteps: [
      "Ensure the Gambling web category stays blocked and review in-app purchase approvals.",
    ],
    resources: [],
  },
  tamper: {
    title: "Protection Setting Turned Off",
    reassurance: "Sometimes OS battery savers disable Accessibility or VPN permissions; check calmly before assuming intentional tampering.",
    conversationStarters: [
      "\"It looks like SproutShield's protection got turned off on your device—let's turn it back on together.\"",
    ],
    nextSteps: [
      "Open SproutShield on the device, verify Accessibility / Web Shield are active, and confirm the Parent PIN is set.",
    ],
    resources: [],
  },
  geofence: {
    title: "Arrival & Departure Alert",
    reassurance: "Triggered when a device enters or exits one of your Saved Places.",
    conversationStarters: [],
    nextSteps: [
      "You can adjust place radii or arrival/departure notifications anytime on the Location page.",
    ],
    resources: [],
  },
  check_in: {
    title: "Family Check-In",
    reassurance: "Your family member tapped Check In from their device.",
    conversationStarters: [],
    nextSteps: [
      "Open the Location page to view their latest pin on the map.",
    ],
    resources: [],
  },
};

export function getGuidanceForCategory(category: string): CategoryGuidance | null {
  const key = (category || "").trim().toLowerCase().replace(/_/g, "-");
  return GUIDANCE_CATALOG[key] || GUIDANCE_CATALOG[(category || "").trim().toLowerCase()] || null;
}
