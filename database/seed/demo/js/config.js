/* js/config.js: every setting the app reads, in one place.
   Pricing is the business model's proposal (from the earlier app). Payment is simulated: no card details are collected. */

export const PRICING = {
  credits: {                    // organizers pay FlowCredits (FC) to send a request; everything else is free
    perRequest: 10,
    welcome: 30,                // given on sign-up
    fcPriceUsd: 0.1,
    unopenedRefundDays: 14,     // a request the sponsor never opens within this many days is refunded
    packs: [
      { id: "p50", fc: 50, bonus: 0, price: 5 },
      { id: "p120", fc: 120, bonus: 20, price: 10 },
      { id: "p260", fc: 260, bonus: 60, price: 20 },
      { id: "p500", fc: 500, bonus: 150, price: 35 },
    ],
  },
  plans: [                      // sponsors pay a monthly plan; receiving and answering requests is included
    { id: "explorer", name: "Explorer", price: 0, who: "For sponsors who want to try the platform.", features: ["1 published listing", "Rule checks on every request", "Requests and Telegram hand-off"] },
    { id: "starter", name: "Starter", price: 39, who: "For small businesses.", features: ["AI listing draft from your policy", "AI scoring with evidence", "Budget tracking"] },
    { id: "professional", name: "Professional", price: 99, recommended: true, who: "For established businesses.", features: ["Telegram desk for your team", "Custom scoring criteria", "Find events and invite organizers", "Up to 5 team members"] },
    { id: "enterprise", name: "Enterprise", price: 249, from: true, who: "For large companies.", features: ["Several listings and brands", "Advanced analytics", "Integration options", "Dedicated support"] },
  ],
  reviewSample: { proposals: 40, minutesBefore: 60, minutesAfter: 15, hourly: 12 }, // "Does it pay for itself?"
};
export const plan = (id) => PRICING.plans.find((p) => p.id === id) || PRICING.plans[0];
export const requestsFor = (fc) => Math.floor((Number(fc) || 0) / PRICING.credits.perRequest);

/* Money is stored in US dollars. Organizers can show it in riel. */
export const CURRENCY = { default: "USD", khrPerUsd: 4100 };

/* The backend (FastAPI + LangGraph). Set from /api/config on the live site; null means the built-in mock (demo).
   On Vercel this comes from the AI_SERVICE_URL env var through /api/config (see docs/HANDOFF.md). */
export const AI = {
  serviceUrl: null,             // e.g. "https://roksponsor-ai.onrender.com"
  useVercelFallback: false,     // live: short drafts may use /api/v1/ai/chat when a structured call fails
  mockDelayMs: 650,             // how long mock calls "think", so loading states are visible
};

export const TELEGRAM = {
  botUsername: "RokSponsorBot", // from TELEGRAM_BOT_USERNAME once the bot exists
};

/* Request status: these labels are used everywhere. */
export const STATUS = {
  sent:      { label: "Sent",       cls: "st-sent" },
  opened:    { label: "Opened",     cls: "st-opened" },
  talking:   { label: "Talking",    cls: "st-talking" },
  agreed:    { label: "Agreed",     cls: "st-agreed" },
  done:      { label: "Done",       cls: "st-done" },
  not_a_fit: { label: "Not a fit",  cls: "st-notfit" },
  withdrawn: { label: "Withdrawn",  cls: "st-withdrawn" },
};
export const SPINE = ["sent", "opened", "talking", "agreed", "done"];

/* Which side may move a request from one status to another (mirrors set_request_status in backend/schema.sql). */
export const TRANSITIONS = {
  sent:      { opened: ["system", "sponsor"], talking: ["sponsor"], not_a_fit: ["sponsor"], withdrawn: ["organizer"] },
  opened:    { talking: ["sponsor"], not_a_fit: ["sponsor"], withdrawn: ["organizer"] },
  talking:   { agreed: ["organizer", "sponsor"], not_a_fit: ["sponsor"], withdrawn: ["organizer"] },
  agreed:    { talking: ["organizer", "sponsor"], done: ["organizer"] },  // agreed → talking is "Undo"
  done: {}, not_a_fit: {}, withdrawn: {},
};

export const CATEGORIES = [
  { id: "cash", label: "Cash" },
  { id: "products", label: "Products" },
  { id: "promo", label: "Promo codes" },
  { id: "services", label: "Service or space" },
  { id: "other", label: "Something else" },
];
export const CATEGORY_FILTERS = [
  { id: "all", label: "All" }, { id: "cash", label: "Cash" }, { id: "products", label: "Products" },
  { id: "promo", label: "Promo codes" }, { id: "services", label: "Services" },
];

export const EVENT_TYPES = ["Hackathon", "Youth programme", "Workshop or bootcamp", "Run or sports", "Concert or music", "Food fair", "Startup event", "Community or volunteering", "Book or arts event", "Festival"];
export const CITIES = ["Phnom Penh", "Siem Reap", "Battambang", "Kampot", "Sihanoukville", "Kampong Chhnang", "Kampong Cham", "Online"];
export const AUDIENCES = ["Students", "Young professionals", "Families", "Founders", "Runners", "Music fans", "Volunteers", "General public"];
export const AGES = ["Under 18", "18–24", "20–30", "25–40", "All ages"];

export const UPLOAD = { maxMb: 20, accept: ".pdf,.pptx,.docx,.txt", label: "PDF, PowerPoint or Word, up to 20 MB" };

export const DEMO = { password: "demo1234", banner: true };
