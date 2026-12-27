/* js/api/seed.js: demo data. Real companies, made-up offers. Everything here is flagged demo: true.
   Times are relative to when the seed is built, so "sent yesterday" stays true on any day. */
import { daysAgo, addDays } from "../lib/util.js";

const IMG = (n) => `img/${n}`;

export const DEMO_ORGS_FOR_SIGNIN = {
  organizer: ["o-myn", "o-arc", "o-scc"],
  sponsor: ["o-grab", "o-smart", "o-aba", "o-monument"],
};

export function buildSeed() {
  const orgs = [
    /* ---------- sponsors ---------- */
    { id: "o-grab", kind: "sponsor", name: "Grab Cambodia", short: "Grab", mark: "G", color: "#00A651", kindLabel: "Rides and delivery", size: "Large", city: "Phnom Penh", replyDays: 3, cover: IMG("city-pickup.jpg"),
      contact: { name: "Vanna Kem", role: "Marketing partnerships", telegram: "grab_kh_partners", phone: "+855 23 999 100", email: "partners.kh@grab.example" },
      team: [{ name: "Vanna Kem", role: "Marketing partnerships · @grab_kh_partners", mark: "VK" }, { name: "Sreyleak Pich", role: "Brand events · reviews requests", mark: "SP" }],
      policy: { name: "Grab-Sponsorship-Policy-2027.pdf", pages: 8, uploadedAt: daysAgo(20) } },
    { id: "o-smart", kind: "sponsor", name: "Smart Axiata", short: "Smart", mark: "S", color: "#4A9B2F", kindLabel: "Mobile network", size: "Large", city: "Phnom Penh", replyDays: 4, cover: IMG("data-pack.jpg"),
      contact: { name: "Dara Sok", role: "Community partnerships", telegram: "smart_youth", phone: "+855 10 200 300", email: "community@smart.example" },
      team: [{ name: "Dara Sok", role: "Community partnerships · @smart_youth", mark: "DS" }],
      policy: { name: "Smart-Community-Sponsorship.pdf", pages: 6, uploadedAt: daysAgo(40) } },
    { id: "o-aba", kind: "sponsor", name: "ABA Bank", short: "ABA", mark: "ABA", color: "#0B5070", kindLabel: "Bank", size: "Large", city: "Phnom Penh", replyDays: 6, cover: IMG("qr-pay.jpg"),
      contact: { name: "Rathana Om", role: "Brand and CSR", telegram: "aba_csr", phone: "+855 23 225 333", email: "csr@aba.example" },
      team: [{ name: "Rathana Om", role: "Brand and CSR · @aba_csr", mark: "RO" }],
      policy: { name: "ABA-CSR-Events-2027.pdf", pages: 10, uploadedAt: daysAgo(60) } },
    { id: "o-brown", kind: "sponsor", name: "Brown Coffee", short: "Brown Coffee", mark: "BR", color: "#4A2E1F", kindLabel: "Café chain", size: "Medium", city: "Phnom Penh", replyDays: 4, cover: IMG("iced-coffee.jpg"),
      contact: { name: "Malis Chea", role: "Marketing", telegram: "browncoffee_kh", phone: "+855 12 800 900", email: "hello@brown.example" },
      team: [{ name: "Malis Chea", role: "Marketing · @browncoffee_kh", mark: "MC" }], policy: null },
    { id: "o-lucky", kind: "sponsor", name: "Lucky Market", short: "Lucky", mark: "LM", color: "#B33A3A", kindLabel: "Supermarket", size: "Medium", city: "Phnom Penh", replyDays: 5, cover: IMG("store-shelves.jpg"),
      contact: { name: "Bopha Lim", role: "Store marketing", telegram: "luckymarket_kh", phone: "+855 23 400 500", email: "marketing@lucky.example" },
      team: [{ name: "Bopha Lim", role: "Store marketing", mark: "BL" }], policy: null },
    { id: "o-monument", kind: "sponsor", name: "Monument Books", short: "Monument", mark: "MB", color: "#1F3864", kindLabel: "Bookstore", size: "Small", city: "Phnom Penh", replyDays: 3, cover: IMG("book-fair.jpg"),
      contact: { name: "Sophea Nuon", role: "Events and community", telegram: "monumentbooks_kh", phone: "+855 23 217 617", email: "events@monument.example" },
      team: [{ name: "Sophea Nuon", role: "Events and community", mark: "SN" }], policy: null },

    { id: "o-lotus", kind: "sponsor", name: "Lotus Print House", short: "Lotus Print", mark: "LP", color: "#25376B", kindLabel: "Printing", size: "Small", city: "Phnom Penh", replyDays: 4, cover: IMG("print-house.svg"),
      contact: { name: "Rotha Meas", role: "Owner", telegram: "lotusprint_pp", phone: "", email: "hello@lotusprint.example" },
      team: [{ name: "Rotha Meas", role: "Owner", mark: "RM" }], policy: null },
    { id: "o-rivers", kind: "sponsor", name: "Three Rivers Water", short: "Three Rivers", mark: "TR", color: "#1F6F9A", kindLabel: "Drinks", size: "Medium", city: "Phnom Penh", replyDays: 5, cover: IMG("river-water.svg"),
      contact: { name: "Kosal Pich", role: "Brand manager", telegram: "threeriverswater", phone: "", email: "brand@threerivers.example" },
      team: [{ name: "Kosal Pich", role: "Brand manager", mark: "KP" }], policy: null },
    { id: "o-palm", kind: "sponsor", name: "Palm Street Studio", short: "Palm Street", mark: "PS", color: "#A8502F", kindLabel: "Photo and video", size: "Small", city: "Siem Reap", replyDays: 3, cover: IMG("photo-studio.svg"),
      contact: { name: "Sreyleak Chan", role: "Photographer", telegram: "palmstreetstudio", phone: "", email: "studio@palmstreet.example" },
      team: [{ name: "Sreyleak Chan", role: "Photographer", mark: "SC" }], policy: null },

    /* ---------- organizers ---------- */
    { id: "o-myn", kind: "organizer", name: "Mekong Youth Network", short: "Mekong Youth Network", mark: "MY", color: "#0F1A16", delivered: 3, city: "Phnom Penh",
      contact: { name: "Sokha Chan", role: "Partnerships lead", telegram: "sokha_myn", phone: "+855 12 345 678", email: "sokha@mekongyouth.example" } },
    { id: "o-arc", kind: "organizer", name: "Angkor Runners Club", short: "Angkor Runners Club", mark: "AR", color: "#B5651D", delivered: 6, city: "Siem Reap",
      contact: { name: "Dara Keo", role: "Race director", telegram: "dara_runs", phone: "+855 17 555 210", email: "dara@angkorrunners.example" } },
    { id: "o-scc", kind: "organizer", name: "Startup Cambodia Club", short: "Startup Cambodia Club", mark: "SC", color: "#2D5BD7", delivered: 4, city: "Phnom Penh",
      contact: { name: "Chenda Ly", role: "Event lead", telegram: "chenda_scc", phone: "+855 96 321 654", email: "chenda@startupclub.example" } },
    { id: "o-slk", kind: "organizer", name: "Sound Lab KH", short: "Sound Lab KH", mark: "SL", color: "#7A3FA0", delivered: 5, city: "Phnom Penh",
      contact: { name: "Vichea Sam", role: "Producer", telegram: "soundlab_kh", phone: "+855 70 111 222", email: "vichea@soundlab.example" } },
    { id: "o-rfc", kind: "organizer", name: "Riverside Food Collective", short: "Riverside Food Collective", mark: "RF", color: "#C26A1B", delivered: 2, city: "Phnom Penh",
      contact: { name: "Nary Heng", role: "Fair manager", telegram: "nary_rfc", phone: "+855 15 444 777", email: "nary@riversidefood.example" } },
    { id: "o-gpv", kind: "organizer", name: "Green Phnom Penh Volunteers", short: "Green PP Volunteers", mark: "GP", color: "#2E7D4F", delivered: 1, city: "Phnom Penh",
      contact: { name: "Piseth Ouk", role: "Volunteer lead", telegram: "piseth_green", phone: "+855 11 909 808", email: "piseth@greenpp.example" } },
    { id: "o-sra", kind: "organizer", name: "Siem Reap Arts Collective", short: "Siem Reap Arts", mark: "SA", color: "#8A4FCF", delivered: 2, city: "Siem Reap",
      contact: { name: "Kanha Prak", role: "Festival director", telegram: "kanha_arts", phone: "+855 81 300 600", email: "kanha@srarts.example" } },
  ];
  for (const o of orgs) o.demo = true;

  const users = [
    ["u-sokha", "sokha@demo.roksponsor.app", "organizer", "Sokha Chan", "o-myn", { telegram: { username: "sokha_myn", phone: "+855 12 345 678" } }],
    ["u-dara", "dara@demo.roksponsor.app", "organizer", "Dara Keo", "o-arc", { telegram: { username: "dara_runs", phone: "" } }],
    ["u-chenda", "chenda@demo.roksponsor.app", "organizer", "Chenda Ly", "o-scc", { telegram: { username: "", phone: "" } }],
    ["u-vichea", "vichea@demo.roksponsor.app", "organizer", "Vichea Sam", "o-slk", {}],
    ["u-nary", "nary@demo.roksponsor.app", "organizer", "Nary Heng", "o-rfc", {}],
    ["u-piseth", "piseth@demo.roksponsor.app", "organizer", "Piseth Ouk", "o-gpv", {}],
    ["u-kanha", "kanha@demo.roksponsor.app", "organizer", "Kanha Prak", "o-sra", {}],
    ["u-vanna", "grab@demo.roksponsor.app", "sponsor", "Vanna Kem", "o-grab", { telegram: { username: "grab_kh_partners" } }],
    ["u-darasok", "smart@demo.roksponsor.app", "sponsor", "Dara Sok", "o-smart", {}],
    ["u-rathana", "aba@demo.roksponsor.app", "sponsor", "Rathana Om", "o-aba", {}],
    ["u-malis", "brown@demo.roksponsor.app", "sponsor", "Malis Chea", "o-brown", {}],
    ["u-bopha", "lucky@demo.roksponsor.app", "sponsor", "Bopha Lim", "o-lucky", {}],
    ["u-sophea", "monument@demo.roksponsor.app", "sponsor", "Sophea Nuon", "o-monument", {}],
  ].map(([id, email, role, name, orgId, extra]) => ({ id, email, role, name, orgId, demo: true, telegram: { username: "", phone: "" }, ...extra }));

  /* ---------- listings ---------- */
  const listings = [
    { id: "l-grab", orgId: "o-grab", published: true, closes: 25, title: "Ride codes so your guests get there and home",
      about: "Up to 1,000 ride codes and a branded pick-up zone, for events of 500+ people in Phnom Penh or Siem Reap. We back events where getting people home safely is part of the plan.",
      objective: "Get young people to try Grab for safe late-night rides",
      gives: [
        { id: "g-grab-codes", category: "promo", label: "GrabCar / GrabTuk ride codes", detail: "30% off, up to $1.50", unit: "codes", unitValue: 1.5, maxQty: 1000, max: 1500, match: "ride|transport|shuttle|home|taxi|tuk|start line|pick-up|late", source: { page: 3 } },
        { id: "g-grab-zone", category: "services", label: "Branded pick-up zone with marshals", detail: "Up to 4 marshals, 6 pm to 1 am", value: 300, max: 300, match: "pick-up|ride|transport|late", source: { page: 4 } },
        { id: "g-grab-cash", category: "cash", label: "Cash", detail: "", max: 1000, match: "shuttle|bus|cash", source: { page: 5 } },
      ],
      wants: [
        { id: "w-grab-zone", label: "Pick-up zone at the entrance", starred: true, match: "pick-up|pick up", source: { page: 6 } },
        { id: "w-grab-post", label: "Announcement post", starred: true, qty: true, match: "announcement|post", source: { page: 6 } },
        { id: "w-grab-ticket", label: "Ride code on tickets", starred: true, match: "ticket|code", source: { page: 6 } },
        { id: "w-grab-logo", label: "Logo on the backdrop", match: "logo|backdrop|screen", source: { page: 7 } },
        { id: "w-grab-booth", label: "Booth in the hall", match: "booth" },
        { id: "w-grab-stage", label: "Thank-you on stage", match: "stage|thank" },
      ],
      requirements: [
        { id: "q-grab-city", label: "In Phnom Penh or Siem Reap", type: "rule", rule: { kind: "city", value: ["Phnom Penh", "Siem Reap"] }, source: { page: 2 } },
        { id: "q-grab-guests", label: "500+ guests", type: "rule", rule: { kind: "minGuests", value: 500 }, source: { page: 2 } },
        { id: "q-grab-notice", label: "21+ days' notice", type: "rule", rule: { kind: "notice", value: 21 }, source: { page: 2 } },
        { id: "q-grab-need", label: "Guests need transport", type: "rule", rule: { kind: "need", value: "transport|ride|home|shuttle|start line|late|pick-up" }, source: { page: 3 } },
        { id: "q-grab-max", label: "$2,500 or less in total", type: "rule", rule: { kind: "maxTotal", value: 2500 }, source: { page: 5 } },
        { id: "q-grab-wants", label: "What you want most", type: "rule", rule: { kind: "wantsMost", value: 3 } },
        { id: "q-grab-codes", label: "Guests get the ride code before the event day", type: "yes_no", accept: ["yes"], source: { page: 4 } },
      ],
      criteria: [
        { name: "Need for rides", description: "Guests clearly need transport: late finish, early start or far venue.", weight: 35 },
        { name: "Audience size", description: "More guests means more people try a ride.", weight: 25 },
        { name: "Brand visibility", description: "Pick-up zone, posts and the code on tickets.", weight: 20 },
        { name: "Organizer track record", description: "Past events delivered and reports sent.", weight: 10 },
        { name: "Value for money", description: "Cost per guest within our limits.", weight: 10 },
      ],
      tiers: [{ name: "Ride partner", total: 2100, summary: "600 codes · pick-up zone · $900 cash" }, { name: "Supporter", total: 900, summary: "600 codes · in return: 1 post, code on tickets" }],
      past: [{ name: "Riverside Night Food Fair 2026", img: IMG("food-fair.jpg"), meta: "3,000 guests · ride codes and pick-up zone · report delivered" }, { name: "Indie Sound Night Vol. 6", img: IMG("concert.jpg"), meta: "600 guests · ride codes · report delivered" }] },

    { id: "l-smart", orgId: "o-smart", published: true, closes: 40, title: "Youth, digital and community events",
      about: "Data packs, venue Wi-Fi and up to $3,000 for youth and digital events across Cambodia. We want young people online, learning and sharing.",
      objective: "Grow data use among students and young people",
      gives: [
        { id: "g-smart-data", category: "products", label: "10 GB data packs", detail: "$4 each", unit: "packs", unitValue: 4, maxQty: 400, max: 1600, match: "data|internet|online|digital|wifi|wi-fi|coding|app", source: { page: 2 } },
        { id: "g-smart-wifi", category: "services", label: "Venue Wi-Fi and charging station", detail: "Set up and staffed for the day", value: 400, max: 400, match: "wifi|wi-fi|internet|charging|hackathon|laptop", source: { page: 3 } },
        { id: "g-smart-cash", category: "cash", label: "Cash", detail: "", max: 3000, match: "cash|laptop|prize", source: { page: 4 } },
      ],
      wants: [
        { id: "w-smart-logo", label: "Logo on the backdrop", starred: true, match: "logo|backdrop|screen" },
        { id: "w-smart-post", label: "Announcement post", starred: true, qty: true, match: "announcement|post" },
        { id: "w-smart-stage", label: "Thank-you on stage", starred: true, match: "stage|thank" },
        { id: "w-smart-booth", label: "SIM sign-up booth", match: "booth" },
      ],
      requirements: [
        { id: "q-smart-city", label: "In Phnom Penh, Siem Reap or Battambang", type: "rule", rule: { kind: "city", value: ["Phnom Penh", "Siem Reap", "Battambang"] } },
        { id: "q-smart-guests", label: "100+ guests", type: "rule", rule: { kind: "minGuests", value: 100 } },
        { id: "q-smart-notice", label: "14+ days' notice", type: "rule", rule: { kind: "notice", value: 14 } },
        { id: "q-smart-need", label: "Youth or digital focus", type: "rule", rule: { kind: "need", value: "youth|student|digital|data|internet|tech|coding|app" } },
      ],
      criteria: [
        { name: "Youth audience", description: "Most guests are 16–30.", weight: 35 },
        { name: "Digital use", description: "The event needs data or connectivity.", weight: 30 },
        { name: "Brand visibility", description: "Logo, posts, stage mention.", weight: 20 },
        { name: "Value for money", description: "Cost per guest.", weight: 15 },
      ],
      tiers: [{ name: "Digital partner", total: 1800, summary: "300 data packs · Wi-Fi station · $200 cash" }, { name: "Supporter", total: 480, summary: "120 data packs" }],
      past: [{ name: "Battambang Code Club Camp", img: IMG("workshop.jpg"), meta: "150 students · data packs · report delivered" }] },

    { id: "l-aba", orgId: "o-aba", published: true, closes: 55, title: "Education, startup and money-skills events",
      about: "Notebooks, QR payment set-up for stalls, and up to $5,000 for education and startup events. We back events that teach money skills.",
      objective: "Teach young people money skills and grow ABA PAY use",
      gives: [
        { id: "g-aba-books", category: "products", label: "Notebooks and pens", detail: "$3 a set", unit: "sets", unitValue: 3, maxQty: 600, max: 1800, match: "student|learn|education|workshop|school", source: { page: 3 } },
        { id: "g-aba-qr", category: "services", label: "ABA PAY QR set-up for stalls", detail: "Staff on site", value: 500, max: 500, match: "payment|qr|cashless|stall|pay", source: { page: 4 } },
        { id: "g-aba-cash", category: "cash", label: "Cash", detail: "Prize money", max: 5000, match: "prize|cash|startup|founder", source: { page: 5 } },
      ],
      wants: [
        { id: "w-aba-logo", label: "Logo on the main screen", starred: true, match: "logo|screen|backdrop" },
        { id: "w-aba-stage", label: "A short stage slot", starred: true, match: "stage|judge|speak" },
        { id: "w-aba-qr", label: "QR payments on site", starred: true, match: "qr|payment" },
        { id: "w-aba-booth", label: "Booth", match: "booth" },
      ],
      requirements: [
        { id: "q-aba-city", label: "In Phnom Penh, Siem Reap or Battambang", type: "rule", rule: { kind: "city", value: ["Phnom Penh", "Siem Reap", "Battambang"] } },
        { id: "q-aba-guests", label: "200+ guests", type: "rule", rule: { kind: "minGuests", value: 200 } },
        { id: "q-aba-notice", label: "30+ days' notice", type: "rule", rule: { kind: "notice", value: 30 } },
        { id: "q-aba-need", label: "Education, startup or payments", type: "rule", rule: { kind: "need", value: "student|startup|education|money|founder|payment|finance|learn" } },
        { id: "q-aba-max", label: "$5,000 or less in total", type: "rule", rule: { kind: "maxTotal", value: 5000 } },
      ],
      criteria: [
        { name: "Learning value", description: "Guests learn a skill.", weight: 30 },
        { name: "Payments on site", description: "Chance to use ABA PAY.", weight: 25 },
        { name: "Audience size", description: "Number of guests.", weight: 25 },
        { name: "Brand visibility", description: "Screen, stage and posts.", weight: 20 },
      ],
      tiers: [{ name: "Main partner", total: 4000, summary: "$3,000 prize money · QR set-up · 150 notebooks" }],
      past: [{ name: "Startup Weekend Phnom Penh 2026", img: IMG("startup-weekend.jpg"), meta: "260 founders · prize money · report delivered" }] },

    { id: "l-brown", orgId: "o-brown", published: true, closes: 28, title: "Coffee and prizes for creative events",
      about: "Iced coffee, gift vouchers and a small space for creative, music and late-night events in Phnom Penh.",
      objective: "Be the coffee young creatives choose",
      gives: [
        { id: "g-brown-coffee", category: "products", label: "Iced coffee", detail: "$2 a cup", unit: "cups", unitValue: 2, maxQty: 300, max: 600, match: "coffee|overnight|night|mentor|snack|drink", source: { page: 1 } },
        { id: "g-brown-voucher", category: "promo", label: "Gift vouchers", detail: "$5 each", unit: "vouchers", unitValue: 5, maxQty: 100, max: 500, match: "prize|winner|voucher", source: { page: 1 } },
        { id: "g-brown-space", category: "services", label: "A space for small events", detail: "Up to 40 people", value: 150, max: 150, match: "workshop|meetup|space", source: { page: 2 } },
      ],
      wants: [
        { id: "w-brown-corner", label: "Coffee corner with our logo", starred: true, match: "coffee|corner|booth" },
        { id: "w-brown-ig", label: "Instagram post", starred: true, match: "post|instagram|announcement" },
        { id: "w-brown-stage", label: "Mention on stage", match: "stage|thank" },
      ],
      requirements: [
        { id: "q-brown-city", label: "In Phnom Penh", type: "rule", rule: { kind: "city", value: ["Phnom Penh"] } },
        { id: "q-brown-guests", label: "100+ guests", type: "rule", rule: { kind: "minGuests", value: 100 } },
        { id: "q-brown-notice", label: "14+ days' notice", type: "rule", rule: { kind: "notice", value: 14 } },
        { id: "q-brown-need", label: "Creative, music or late-night", type: "rule", rule: { kind: "need", value: "coffee|creative|art|music|mentor|night|overnight|hackathon" } },
      ],
      criteria: [{ name: "Creative audience", description: "", weight: 40 }, { name: "Coffee moment", description: "A time guests need coffee.", weight: 40 }, { name: "Visibility", description: "", weight: 20 }],
      tiers: [{ name: "Coffee partner", total: 500, summary: "200 iced coffees · 20 vouchers" }], past: [] },

    { id: "l-lucky", orgId: "o-lucky", published: true, closes: 33, title: "Water and snacks for long events",
      about: "Drinking water, snacks and up to $800 for long or outdoor events in Phnom Penh and Sihanoukville.",
      objective: "Be the supermarket families think of",
      gives: [
        { id: "g-lucky-water", category: "products", label: "Water and snacks", detail: "$1 a pack", unit: "packs", unitValue: 1, maxQty: 800, max: 800, match: "water|snack|food|drink|run|finish|outdoor|long", source: { page: 1 } },
        { id: "g-lucky-cash", category: "cash", label: "Cash", detail: "", max: 800, match: "cash|ingredient|prize", source: { page: 2 } },
      ],
      wants: [
        { id: "w-lucky-banner", label: "Logo on the banner", starred: true, match: "logo|banner|backdrop" },
        { id: "w-lucky-sample", label: "Sampling booth", starred: true, match: "booth|sampling" },
        { id: "w-lucky-post", label: "Announcement post", match: "post|announcement" },
      ],
      requirements: [
        { id: "q-lucky-city", label: "In Phnom Penh or Sihanoukville", type: "rule", rule: { kind: "city", value: ["Phnom Penh", "Sihanoukville"] } },
        { id: "q-lucky-guests", label: "300+ guests", type: "rule", rule: { kind: "minGuests", value: 300 } },
        { id: "q-lucky-notice", label: "21+ days' notice", type: "rule", rule: { kind: "notice", value: 21 } },
        { id: "q-lucky-need", label: "Guests need water or food", type: "rule", rule: { kind: "need", value: "water|snack|food|drink|overnight|run|outdoor" } },
      ],
      criteria: [{ name: "Families and crowds", description: "", weight: 50 }, { name: "Sampling chance", description: "", weight: 30 }, { name: "Visibility", description: "", weight: 20 }],
      tiers: [], past: [] },

    { id: "l-monument", orgId: "o-monument", published: true, closes: 45, title: "Books as prizes for learning events",
      about: "Books as prizes and a pop-up book stall for learning, reading and student events.",
      objective: "Get more young Cambodians reading",
      gives: [
        { id: "g-mb-books", category: "products", label: "Books as prizes", detail: "$10 each", unit: "books", unitValue: 10, maxQty: 50, max: 500, match: "prize|winner|book|read|learn", source: { page: 1 } },
        { id: "g-mb-stall", category: "services", label: "Pop-up book stall", detail: "Staffed by our team", value: 200, max: 200, match: "stall|book|fair", source: { page: 1 } },
      ],
      wants: [
        { id: "w-mb-stall", label: "Pop-up stall on site", starred: true, match: "stall|booth" },
        { id: "w-mb-cert", label: "Logo on certificates", starred: true, match: "certificate|logo" },
        { id: "w-mb-post", label: "Announcement post", match: "post|announcement" },
      ],
      requirements: [
        { id: "q-mb-city", label: "In Phnom Penh or Siem Reap", type: "rule", rule: { kind: "city", value: ["Phnom Penh", "Siem Reap"] } },
        { id: "q-mb-guests", label: "50+ guests", type: "rule", rule: { kind: "minGuests", value: 50 } },
        { id: "q-mb-notice", label: "21+ days' notice", type: "rule", rule: { kind: "notice", value: 21 } },
        { id: "q-mb-need", label: "Learning or reading", type: "rule", rule: { kind: "need", value: "learn|read|book|literacy|writing|school" } },
        { id: "q-mb-kids", label: "Do you run a reading or writing activity?", type: "yes_no", accept: ["yes"] },
      ],
      criteria: [{ name: "Learning focus", description: "", weight: 50 }, { name: "Young readers", description: "", weight: 30 }, { name: "Visibility", description: "", weight: 20 }],
      tiers: [], past: [{ name: "Mekong Youth Hack 2026", img: IMG("hackathon.jpg"), meta: "380 students · books as prizes · report delivered" }] },

    { id: "l-lotus", orgId: "o-lotus", published: true, closes: 58, title: "Banners and badges for campus events",
      about: "Printed banners, name badges and up to $400 of printing for student and campus events in Phnom Penh.",
      objective: "Become the print shop students think of first",
      gives: [
        { id: "g-lotus-banner", category: "products", label: "Banners", detail: "Up to 3 m wide", unit: "banners", unitValue: 40, maxQty: 5, max: 200, match: "banner|backdrop|print|sign" },
        { id: "g-lotus-badge", category: "products", label: "Badges", detail: "Printed name badges", unit: "badges", unitValue: 0.5, maxQty: 400, max: 200, match: "badge|name tag|lanyard" },
      ],
      wants: [
        { id: "w-lotus-logo", label: "Logo on the banner", starred: true, match: "logo|banner" },
        { id: "w-lotus-post", label: "Announcement post", starred: true, match: "post|announcement" },
        { id: "w-lotus-thanks", label: "Thank-you on stage", match: "stage|thank" },
      ],
      requirements: [
        { id: "q-lotus-city", label: "In Phnom Penh", type: "rule", rule: { kind: "city", value: ["Phnom Penh"] } },
        { id: "q-lotus-guests", label: "100+ guests", type: "rule", rule: { kind: "minGuests", value: 100 } },
        { id: "q-lotus-notice", label: "14+ days' notice", type: "rule", rule: { kind: "notice", value: 14 } },
        { id: "q-lotus-need", label: "Student or campus", type: "rule", rule: { kind: "need", value: "student|campus|university|school|youth" } },
      ],
      criteria: [], tiers: [], past: [] },
    { id: "l-rivers", orgId: "o-rivers", published: true, closes: 62, title: "Cold water for runs and clean-ups",
      about: "Bottled water and cool boxes for outdoor events: runs, clean-up days and sports.",
      objective: "Be the water people drink at outdoor events",
      gives: [
        { id: "g-rivers-water", category: "products", label: "Drinks", detail: "500 ml bottled water", unit: "bottles", unitValue: 0.3, maxQty: 2000, max: 600, match: "water|drink|hydration|bottle" },
        { id: "g-rivers-box", category: "services", label: "Cool boxes", detail: "With ice, set up on site", value: 150, max: 150, match: "cool|ice|water station" },
      ],
      wants: [
        { id: "w-rivers-booth", label: "Water station with our logo", starred: true, match: "station|booth|stand" },
        { id: "w-rivers-post", label: "Announcement post", starred: true, match: "post|announcement" },
        { id: "w-rivers-shirt", label: "Logo on shirts", match: "shirt|t-shirt" },
      ],
      requirements: [
        { id: "q-rivers-city", label: "In Phnom Penh, Siem Reap or Kampong Chhnang", type: "rule", rule: { kind: "city", value: ["Phnom Penh", "Siem Reap", "Kampong Chhnang"] } },
        { id: "q-rivers-guests", label: "200+ guests", type: "rule", rule: { kind: "minGuests", value: 200 } },
        { id: "q-rivers-need", label: "Outdoor", type: "rule", rule: { kind: "need", value: "outdoor|run|race|clean|river|park|sport|walk" } },
        { id: "q-rivers-notice", label: "14+ days' notice", type: "rule", rule: { kind: "notice", value: 14 } },
      ],
      criteria: [], tiers: [], past: [] },
    { id: "l-palm", orgId: "o-palm", published: true, closes: 70, title: "A photographer for community events",
      about: "A photographer for your event day and a short video you can share, for community and volunteer events.",
      objective: "Show our work at events that matter to people",
      gives: [
        { id: "g-palm-photo", category: "services", label: "Photo set-up", detail: "One photographer for up to 6 hours", value: 250, max: 250, match: "photo|photographer|picture" },
        { id: "g-palm-video", category: "services", label: "Short video", detail: "60 seconds, edited", value: 150, max: 150, match: "video|film|reel" },
      ],
      wants: [
        { id: "w-palm-credit", label: "Credit on every photo", starred: true, match: "credit|photo" },
        { id: "w-palm-post", label: "Announcement post", starred: true, match: "post|announcement" },
      ],
      requirements: [
        { id: "q-palm-city", label: "In Siem Reap or Phnom Penh", type: "rule", rule: { kind: "city", value: ["Siem Reap", "Phnom Penh"] } },
        { id: "q-palm-guests", label: "100+ guests", type: "rule", rule: { kind: "minGuests", value: 100 } },
        { id: "q-palm-need", label: "Community", type: "rule", rule: { kind: "need", value: "community|volunteer|charity|family|festival|clean" } },
        { id: "q-palm-notice", label: "21+ days' notice", type: "rule", rule: { kind: "notice", value: 21 } },
      ],
      criteria: [], tiers: [], past: [] },
  ];
  const BUDGET = { "l-grab": [3000, 6000], "l-smart": [4000, 8000], "l-aba": [6000, 12000], "l-brown": [500, 2000], "l-lucky": [800, 2200], "l-monument": [0, 900] };
  for (const l of listings) { l.demo = true; l.updatedAt = daysAgo(10); const b = BUDGET[l.id]; if (b) l.budget = { period: "Jan–Mar 2027", cash: b[0], inkind: b[1], since: daysAgo(30) }; }

  /* ---------- events ---------- */
  const E = (o) => ({ dateKind: o.end && o.end !== o.start ? "range" : "one", listed: true, demo: true, needs: [], offers: [], fields: {}, createdAt: daysAgo(30), ...o });
  const needs = (...l) => l.map(([label, page]) => ({ label, on: true, source: page ? { page } : null }));
  const events = [
    E({ id: "e-myh27", orgId: "o-myn", name: "Mekong Youth Hack 2027", type: "Hackathon", city: "Phnom Penh", venue: "Raintree Hall, Toul Kork", start: "2027-02-13", end: "2027-02-14",
      description: "A 48-hour hackathon where 600 university students build apps for transport and digital payments. The hall closes at midnight on day one, so many students need a ride home.",
      guests: 600, guestsLast: 380, audience: "Students", age: "18–24", cover: IMG("hackathon.jpg"),
      needs: needs(["Rides home for students after midnight", 4], ["Cash for late-night shuttle buses", 4], ["Mobile data for the teams", 5], ["Coffee and snacks overnight", 5]),
      offers: ["Pick-up zone at the main entrance", "Announcement posts", "Logo on the backdrop", "Booth in the hall", "Thank-you on stage"],
      proposal: { name: "Mekong-Youth-Hack-2027.pdf", pages: 12, size: 2.4e6 } }),
    E({ id: "e-boot", orgId: "o-myn", name: "Youth Digital Skills Bootcamp", type: "Workshop or bootcamp", city: "Phnom Penh", venue: "Mekong Youth Hub", start: "2027-02-27", end: "2027-03-07",
      description: "A nine-day bootcamp where 120 young people learn coding, design and digital marketing. Every learner needs mobile data to practise at home.",
      guests: 120, guestsLast: 90, audience: "Students", age: "18–24", cover: IMG("workshop.jpg"),
      needs: needs(["Mobile data for every learner"], ["Cash for laptop rental"]), offers: ["Logo on the backdrop", "Announcement post", "Thank-you on stage"],
      proposal: { name: "Digital-Skills-Bootcamp.pdf", pages: 6, size: 1.1e6 } }),
    E({ id: "e-myh26", orgId: "o-myn", name: "Mekong Youth Hack 2026", type: "Hackathon", city: "Phnom Penh", venue: "Raintree Hall, Toul Kork", start: "2026-03-14", end: "2026-03-15",
      description: "A 48-hour hackathon for 380 students.", guests: 380, audience: "Students", age: "18–24", cover: IMG("book-fair.jpg"), listed: false, past: true }),
    E({ id: "e-run", orgId: "o-arc", name: "Angkor Sunrise Run 2027", type: "Run or sports", city: "Siem Reap", venue: "Angkor Park, west gate", start: "2027-02-13", end: "2027-02-13",
      description: "A 10 km sunrise run past the temples for 1,200 runners. The start is at 5:30 at the west gate, so runners need transport to the start line before dawn.",
      guests: 1200, guestsLast: 950, audience: "Runners", age: "All ages", cover: IMG("sunrise-run.jpg"),
      needs: needs(["Transport to the start line before dawn", 3], ["Water and snacks at the finish", 4], ["Coffee at the finish line", 4]),
      offers: ["Pick-up zone at the start", "Announcement post", "Ride code on the confirmation", "Logo on tickets"],
      proposal: { name: "Angkor-Sunrise-Run-2027.pdf", pages: 9, size: 3.0e6 } }),
    E({ id: "e-indie", orgId: "o-slk", name: "Indie Sound Night Vol. 7", type: "Concert or music", city: "Phnom Penh", venue: "Sound Lab Warehouse, BKK1", start: "2027-01-23", end: "2027-01-23",
      description: "An all-local indie music night for 600 fans. The show ends after midnight, so guests need late-night rides home.",
      guests: 600, guestsLast: 520, audience: "Music fans", age: "18–24", cover: IMG("concert.jpg"),
      needs: needs(["Late-night rides home"], ["Drinks for the crowd"]), offers: ["Announcement posts", "Ride code on tickets", "Logo on the stage screen"],
      proposal: { name: "Indie-Sound-Night-7.pdf", pages: 5, size: 0.9e6 } }),
    E({ id: "e-food", orgId: "o-rfc", name: "Riverside Night Food Fair", type: "Food fair", city: "Phnom Penh", venue: "Sisowath Quay", start: "2027-01-30", end: "2027-01-30",
      description: "Forty street-food stalls along the river for 3,000 guests over one night. Guests need a pick-up zone at the end of the night, and stalls want cashless payments.",
      guests: 3000, guestsLast: 2400, audience: "General public", age: "All ages", cover: IMG("food-fair.jpg"),
      needs: needs(["Pick-up zone for guests"], ["Cash prizes for the best stall"], ["QR payments for stalls"], ["Ingredients for 40 stalls"]),
      offers: ["Pick-up zone at the gate", "Announcement posts", "Logo on the backdrop", "Booth"],
      proposal: { name: "Riverside-Food-Fair.pdf", pages: 7, size: 1.6e6 } }),
    E({ id: "e-clean", orgId: "o-gpv", name: "Tonle Sap Clean-up Day", type: "Community or volunteering", city: "Phnom Penh", venue: "Chroy Changvar riverside", start: "2027-01-16", end: "2027-01-16",
      description: "250 volunteers clean the riverbank for a day. Volunteers need rides to the site early in the morning, and bags for rubbish.",
      guests: 250, guestsLast: 180, audience: "Volunteers", age: "All ages", cover: IMG("river-cleanup.jpg"),
      needs: needs(["Rides for volunteers to the site"], ["Rubbish bags and gloves"]), offers: ["Announcement post", "Logo on volunteer shirts"],
      proposal: { name: "Tonle-Sap-Clean-up.pdf", pages: 4, size: 0.6e6 } }),
    E({ id: "e-sw", orgId: "o-scc", name: "Startup Weekend Phnom Penh 2027", type: "Startup event", city: "Phnom Penh", venue: "Riverside Hub", start: "2027-03-06", end: "2027-03-07",
      description: "Two days where 300 founders build and pitch a startup from scratch. Pitches run until 11 pm on Sunday, so many guests need a safe ride home.",
      guests: 300, guestsLast: 260, audience: "Founders", age: "20–30", cover: IMG("startup-weekend.jpg"),
      needs: needs(["Rides home after 11 pm"], ["Cash prizes"], ["Mobile data"], ["Coffee for mentors"]),
      offers: ["Pick-up spot at the door", "Announcement posts", "Logo on the pitch screen", "Judge seat"],
      proposal: { name: "Startup-Weekend-PP-2027.pdf", pages: 10, size: 2.0e6 } }),
    E({ id: "e-lantern", orgId: "o-sra", name: "Siem Reap Lantern Night 2027", type: "Festival", city: "Siem Reap", venue: "Old Market riverside", start: "2027-01-09", end: "2027-01-09",
      description: "A lantern walk along the Siem Reap river for 900 guests. It ends at 10 pm, so families need rides back to their hotels.",
      guests: 900, guestsLast: 700, audience: "Families", age: "All ages", cover: IMG("food-fair.jpg"),
      needs: needs(["Rides back to hotels after 10 pm"]), offers: ["Pick-up zone at the end of the walk", "Announcement posts", "Ride code on tickets", "Logo on lanterns"] }),
    E({ id: "e-food26", orgId: "o-rfc", name: "Riverside Night Food Fair 2026", type: "Food fair", city: "Phnom Penh", venue: "Sisowath Quay", start: "2026-02-07", end: "2026-02-07",
      description: "Street-food night for 3,000 guests.", guests: 3000, audience: "General public", cover: IMG("food-fair.jpg"), listed: false, past: true }),
    E({ id: "e-indie6", orgId: "o-slk", name: "Indie Sound Night Vol. 6", type: "Concert or music", city: "Phnom Penh", venue: "Sound Lab Warehouse, BKK1", start: "2026-09-19", end: "2026-09-19",
      description: "Indie music night for 600 fans.", guests: 600, audience: "Music fans", cover: IMG("concert.jpg"), listed: false, past: true }),
  ];

  /* ---------- requests ---------- */
  const H = (to, d, by, source = "web") => ({ to, at: daysAgo(d), by, source });
  const R = (o) => {
    const tiers = o.tiers || [{ id: "t1", name: o.tierName || "Partner", main: true, items: o.items, returns: o.returns }];
    const main = tiers.find((t) => t.main);
    const agreed = o.agreed ? { tierId: main.id, tierName: main.name, total: main.items.reduce((s, i) => s + i.value, 0), by: o.agreed.by, at: o.agreed.at } : null;
    const paidFc = o.orgId === "o-myn" && o.history[0].at > daysAgo(40) ? 10 : 0;
    return { demo: true, answers: {}, report: null, decline: null, phone: "", currency: "USD", paidFc, ...o, tiers, items: main.items, returns: main.returns, agreed, createdAt: o.history[0].at, updatedAt: o.history[o.history.length - 1].at, status: o.history[o.history.length - 1].to };
  };
  const it = (giveId, label, value, extra = {}) => ({ giveId, label, value, ...extra });
  const ret = (wantId, label, extra = {}) => ({ wantId, label, on: true, ...extra });
  const grabRet = (...ids) => ids.map((i) => ({ zone: ret("w-grab-zone", "Pick-up zone at the entrance"), post: ret("w-grab-post", "Announcement post", { qty: 2 }), ticket: ret("w-grab-ticket", "Ride code on tickets"), logo: ret("w-grab-logo", "Logo on the backdrop"), booth: ret("w-grab-booth", "Booth in the hall") }[i]));
  const requests = [
    R({ id: "r-myh-grab", eventId: "e-myh27", listingId: "l-grab", orgId: "o-myn", sponsorOrgId: "o-grab",
      items: [it("g-grab-codes", "GrabCar / GrabTuk ride codes", 900, { qty: 600, note: "On the ticket confirmation" }), it("g-grab-zone", "Branded pick-up zone with marshals", 300, { note: "Saturday 10 pm to 1 am" }), it("g-grab-cash", "Cash", 900, { note: "Late-night shuttle buses" })],
      returns: grabRet("zone", "post", "ticket", "logo"), answers: { "q-grab-codes": "yes" },
      tiers: [
        { id: "t1", name: "Ride partner", main: true, items: [it("g-grab-codes", "GrabCar / GrabTuk ride codes", 900, { qty: 600, note: "On the ticket confirmation" }), it("g-grab-zone", "Branded pick-up zone with marshals", 300, { note: "Saturday 10 pm to 1 am" }), it("g-grab-cash", "Cash", 900, { note: "Late-night shuttle buses" })], returns: grabRet("zone", "post", "ticket", "logo") },
        { id: "t2", name: "Ride codes only", main: false, items: [it("g-grab-codes", "GrabCar / GrabTuk ride codes", 900, { qty: 600 })], returns: [ret("w-grab-post", "Announcement post", { qty: 1 }), ret("w-grab-ticket", "Ride code on tickets")] },
      ],
      note: "Our hall closes at midnight on day one, so 600 students need a safe ride home. We'd love Grab to be our ride partner: a branded pick-up zone at the entrance, two announcement posts, and your ride code on every ticket.",
      telegram: "sokha_myn", phone: "+855 12 345 678", talkMode: "link",
      history: [H("sent", 9, "organizer"), H("opened", 8, "system", "system"), H("talking", 1, "sponsor", "telegram")] }),
    R({ id: "r-boot-smart", eventId: "e-boot", listingId: "l-smart", orgId: "o-myn", sponsorOrgId: "o-smart",
      items: [it("g-smart-data", "10 GB data packs", 480, { qty: 120 }), it("g-smart-cash", "Cash", 250, { note: "Laptop rental" })],
      returns: [ret("w-smart-logo", "Logo on the backdrop"), ret("w-smart-post", "Announcement post", { qty: 1 }), ret("w-smart-stage", "Thank-you on stage")],
      note: "Our learners need mobile data to practise at home. We'd love Smart to keep them online for the nine days.", telegram: "sokha_myn", talkMode: "link",
      agreed: { gives: "120 data packs · $250 cash", gets: "Logo on the backdrop · announcement post · thank-you on stage", amount: 730, by: "organizer", at: daysAgo(3) },
      history: [H("sent", 20, "organizer"), H("opened", 19, "system", "system"), H("talking", 12, "sponsor"), H("agreed", 3, "organizer")] }),
    R({ id: "r-myh-brown", eventId: "e-myh27", listingId: "l-brown", orgId: "o-myn", sponsorOrgId: "o-brown",
      items: [it("g-brown-coffee", "Iced coffee", 400, { qty: 200, note: "Overnight on Saturday" }), it("g-brown-voucher", "Gift vouchers", 100, { qty: 20, note: "Prizes for the top teams" })],
      returns: [ret("w-brown-corner", "Coffee corner with our logo"), ret("w-brown-ig", "Instagram post", { qty: 1 })],
      note: "Six hundred students coding through the night will need a lot of coffee. A Brown Coffee corner would be the heart of the hall.", telegram: "sokha_myn",
      history: [H("sent", 3, "organizer"), H("opened", 1, "system", "system")] }),
    R({ id: "r-myh-aba", eventId: "e-myh27", listingId: "l-aba", orgId: "o-myn", sponsorOrgId: "o-aba",
      items: [it("g-aba-books", "Notebooks and pens", 1800, { qty: 600 }), it("g-aba-cash", "Cash", 500, { note: "Prize money" })],
      returns: [ret("w-aba-logo", "Logo on the main screen"), ret("w-aba-stage", "A short stage slot")],
      note: "Students are building payment apps all weekend: a perfect stage for ABA.", telegram: "sokha_myn",
      history: [H("sent", 16, "organizer")] }),
    R({ id: "r-myh26-mb", eventId: "e-myh26", listingId: "l-monument", orgId: "o-myn", sponsorOrgId: "o-monument",
      items: [it("g-mb-books", "Books as prizes", 300, { qty: 30 }), it("g-mb-stall", "Pop-up book stall", 200)],
      returns: [ret("w-mb-stall", "Pop-up stall on site"), ret("w-mb-cert", "Logo on certificates")], note: "", telegram: "sokha_myn",
      agreed: { gives: "30 books · pop-up stall", gets: "Pop-up stall on site · logo on certificates", amount: 500, by: "sponsor", at: daysAgo(330) },
      report: { guests: 380, numbers: [{ label: "Books given as prizes", value: "30" }], proofs: [], summary: "380 students came. All 30 books went to the winning teams, and the pop-up stall sold 112 books over the weekend.", sentAt: daysAgo(262) },
      history: [H("sent", 360, "organizer"), H("opened", 358, "system", "system"), H("talking", 350, "sponsor"), H("agreed", 330, "sponsor"), H("done", 262, "organizer")] }),
    R({ id: "r-run-grab", eventId: "e-run", listingId: "l-grab", orgId: "o-arc", sponsorOrgId: "o-grab",
      items: [it("g-grab-codes", "GrabCar / GrabTuk ride codes", 1500, { qty: 1000, note: "Emailed with the race confirmation" }), it("g-grab-zone", "Branded pick-up zone with marshals", 300, { note: "Saturday 4 am to 6 am" }), it("g-grab-cash", "Cash", 900, { note: "Shuttle vans from town" })],
      returns: [ret("w-grab-zone", "Pick-up zone at the start"), ret("w-grab-post", "Announcement post", { qty: 1 }), ret("w-grab-ticket", "Ride code on the confirmation"), ret("w-grab-logo", "Logo on tickets")],
      answers: { "q-grab-codes": "yes" },
      tiers: [
        { id: "t1", name: "Start-line partner", main: true, items: [it("g-grab-codes", "GrabCar / GrabTuk ride codes", 1500, { qty: 1000, note: "Emailed with the race confirmation" }), it("g-grab-zone", "Branded pick-up zone with marshals", 300, { note: "Saturday 4 am to 6 am" }), it("g-grab-cash", "Cash", 900, { note: "Shuttle vans from town" })], returns: [ret("w-grab-zone", "Pick-up zone at the start"), ret("w-grab-post", "Announcement post", { qty: 1 }), ret("w-grab-ticket", "Ride code on the confirmation"), ret("w-grab-logo", "Logo on tickets")] },
        { id: "t2", name: "Supporter", main: false, items: [it("g-grab-codes", "GrabCar / GrabTuk ride codes", 1200, { qty: 800 })], returns: [ret("w-grab-post", "Announcement post", { qty: 1 })] },
      ],
      note: "1,200 runners need to reach the west gate before 5:30. A Grab pick-up zone and ride codes would get everyone to the start safely.", telegram: "dara_runs", phone: "+855 17 555 210",
      history: [H("sent", 1, "organizer")] }),
    R({ id: "r-indie-grab", eventId: "e-indie", listingId: "l-grab", orgId: "o-slk", sponsorOrgId: "o-grab",
      items: [it("g-grab-codes", "GrabCar / GrabTuk ride codes", 1200, { qty: 800 }), it("g-grab-cash", "Cash", 600, { note: "Late-night shuttle" })],
      returns: [ret("w-grab-post", "Announcement post", { qty: 2 }), ret("w-grab-ticket", "Ride code on tickets"), ret("w-grab-logo", "Logo on the stage screen")], answers: { "q-grab-codes": "yes" },
      note: "Our show ends after midnight. We want every fan to get home safely with Grab.", telegram: "soundlab_kh",
      history: [H("sent", 2, "organizer")] }),
    R({ id: "r-food-grab", eventId: "e-food", listingId: "l-grab", orgId: "o-rfc", sponsorOrgId: "o-grab",
      items: [it("g-grab-codes", "GrabCar / GrabTuk ride codes", 1500, { qty: 1000 }), it("g-grab-zone", "Branded pick-up zone with marshals", 300), it("g-grab-cash", "Cash", 1000, { note: "Best-stall prize" })],
      returns: [ret("w-grab-zone", "Pick-up zone at the gate"), ret("w-grab-post", "Announcement post", { qty: 2 }), ret("w-grab-logo", "Logo on the backdrop"), ret("w-grab-booth", "Booth")], answers: { "q-grab-codes": "no" },
      note: "3,000 guests leave the riverside at the same time. A Grab pick-up zone would make the end of the night calm and safe.", telegram: "nary_rfc",
      history: [H("sent", 2, "organizer"), H("opened", 1, "system", "system")] }),
    R({ id: "r-clean-grab", eventId: "e-clean", listingId: "l-grab", orgId: "o-gpv", sponsorOrgId: "o-grab",
      items: [it("g-grab-codes", "GrabCar / GrabTuk ride codes", 375, { qty: 250 }), it("g-grab-cash", "Cash", 225, { note: "Rubbish bags and gloves" })],
      returns: [ret("w-grab-post", "Announcement post", { qty: 1 })], answers: { "q-grab-codes": "yes" },
      note: "Our volunteers start at 6 am across the river. Ride codes would get them there on time.", telegram: "piseth_green",
      history: [H("sent", 3, "organizer")] }),
    R({ id: "r-lantern-grab", eventId: "e-lantern", listingId: "l-grab", orgId: "o-sra", sponsorOrgId: "o-grab",
      items: [it("g-grab-codes", "GrabCar / GrabTuk ride codes", 900, { qty: 600 }), it("g-grab-zone", "Branded pick-up zone with marshals", 300)],
      returns: [ret("w-grab-zone", "Pick-up zone at the end of the walk"), ret("w-grab-post", "Announcement post", { qty: 2 }), ret("w-grab-ticket", "Ride code on tickets")], answers: { "q-grab-codes": "yes" },
      note: "Families walk back to hotels across town at 10 pm. Grab would make it easy.", telegram: "kanha_arts", talkMode: "link",
      agreed: { gives: "600 ride codes · pick-up zone with marshals", gets: "Pick-up zone at the end of the walk · 2 announcement posts · ride code on tickets", amount: 1200, by: "sponsor", at: daysAgo(5) },
      history: [H("sent", 21, "organizer"), H("opened", 20, "system", "system"), H("talking", 15, "sponsor", "telegram"), H("agreed", 5, "sponsor", "telegram")] }),
    R({ id: "r-food26-grab", eventId: "e-food26", listingId: "l-grab", orgId: "o-rfc", sponsorOrgId: "o-grab",
      items: [it("g-grab-codes", "GrabCar / GrabTuk ride codes", 1500, { qty: 1000 }), it("g-grab-zone", "Branded pick-up zone with marshals", 300)],
      returns: [ret("w-grab-zone", "Pick-up zone at the gate"), ret("w-grab-post", "Announcement post", { qty: 2 })], note: "", telegram: "nary_rfc",
      agreed: { gives: "1,000 ride codes · pick-up zone", gets: "Pick-up zone · 2 posts", amount: 1800, by: "sponsor", at: daysAgo(340) },
      report: { guests: 3100, numbers: [{ label: "Ride codes used", value: "812" }], proofs: [], summary: "3,100 guests came and 812 ride codes were used. The pick-up zone moved about 400 cars between 9 pm and midnight.", sentAt: daysAgo(310) },
      history: [H("sent", 370, "organizer"), H("opened", 369, "system", "system"), H("talking", 360, "sponsor"), H("agreed", 340, "sponsor"), H("done", 310, "organizer")] }),
    R({ id: "r-indie6-grab", eventId: "e-indie6", listingId: "l-grab", orgId: "o-slk", sponsorOrgId: "o-grab",
      items: [it("g-grab-codes", "GrabCar / GrabTuk ride codes", 900, { qty: 600 })], returns: [ret("w-grab-post", "Announcement post", { qty: 1 }), ret("w-grab-ticket", "Ride code on tickets")], note: "", telegram: "soundlab_kh",
      agreed: { gives: "600 ride codes", gets: "Announcement post · ride code on tickets", amount: 900, by: "organizer", at: daysAgo(110) },
      report: { guests: 640, numbers: [{ label: "Ride codes used", value: "377" }], proofs: [], summary: "640 fans came and 377 ride codes were used after the show.", sentAt: daysAgo(90) },
      history: [H("sent", 130, "organizer"), H("opened", 128, "system", "system"), H("talking", 120, "sponsor"), H("agreed", 110, "organizer"), H("done", 90, "organizer")] }),
  ];

  const N = (orgId, text, href, d, read = false) => ({ id: "n-" + Math.random().toString(36).slice(2, 9), orgId, text, href, at: daysAgo(d), read });
  const notifications = [
    N("o-myn", "Grab Cambodia messaged you on Telegram about Mekong Youth Hack 2027.", "#/requests/r-myh-grab", 1),
    N("o-myn", "Brown Coffee opened your request for Mekong Youth Hack 2027.", "#/requests/r-myh-brown", 1),
    N("o-myn", "Smart Axiata agreed: send them your report after the bootcamp.", "#/requests/r-boot-smart", 3, true),
    N("o-grab", "New request: Angkor Sunrise Run 2027 from Angkor Runners Club.", "#/inbox/r-run-grab", 1),
    N("o-grab", "New request: Indie Sound Night Vol. 7 from Sound Lab KH.", "#/inbox/r-indie-grab", 2),
    N("o-grab", "Siem Reap Arts Collective agreed the terms on Telegram.", "#/inbox/r-lantern-grab", 5, true),
  ];

  /* ---------- credits (organizers), plans and invoices (sponsors) ---------- */
  const L = (d, text, n, bal) => ({ at: daysAgo(d), text, n, bal });
  const wallets = {
    "o-myn": { fc: 40, ledger: [L(3, "Sent to Brown Coffee: Mekong Youth Hack 2027", -10, 40), L(9, "Sent to Grab Cambodia: Mekong Youth Hack 2027", -10, 50), L(16, "Sent to ABA Bank: Mekong Youth Hack 2027", -10, 60), L(20, "Sent to Smart Axiata: Youth Digital Skills Bootcamp", -10, 70), L(22, "Bought 50 FC for $5", 50, 80), L(60, "Welcome credits", 30, 30)] },
  };
  for (const o of orgs) if (o.kind === "organizer" && !wallets[o.id]) wallets[o.id] = { fc: 30, ledger: [L(40, "Welcome credits", 30, 30)] };
  const PLAN = { "o-grab": "professional", "o-smart": "starter", "o-aba": "professional" };
  const billing = {};
  for (const o of orgs) if (o.kind === "sponsor") {
    const planId = PLAN[o.id] || "explorer", price = { professional: 99, starter: 39 }[planId] || 0;
    billing[o.id] = { plan: planId, next: null, renews: addDays(9), invoices: price ? [21, 51, 82].map((d) => ({ at: daysAgo(d), plan: planId, amount: price })) : [] };
  }
  /* one saved request, so My requests → Drafts isn't empty */
  const drafts = { "o-myn": { "e-myh27|l-lucky": { eventId: "e-myh27", listingId: "l-lucky", savedAt: daysAgo(2), manualAt: daysAgo(2), currency: "USD", answers: {}, note: "",
    tiers: [{ id: "t1", name: "Snack partner", main: true, items: [{ giveId: "g-lucky-water", label: "Water and snacks", qty: 600, value: 600, note: "Overnight on Saturday" }], returns: [{ wantId: "w-lucky-banner", label: "Logo on the banner", qty: 1 }] }] } } };

  return { version: 4, seededAt: Date.now(), users, orgs, listings, events, requests, notifications, invites: [], drafts, wallets, billing, session: null };
}
