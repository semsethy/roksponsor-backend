"""Typed shapes. Two kinds:
  * What the model must return (LangChain `with_structured_output` turns these into Gemini's JSON schema, and the
    answer is parsed and validated against them: "typed JSON back").
  * What each endpoint receives (request bodies).
Response bodies are plain dicts in the shapes of docs/AI_CONTRACT.md, built by code in the graphs.
"""
from __future__ import annotations

from typing import Optional

from pydantic import BaseModel, Field, field_validator


# ---------- model outputs ----------
class Cited(BaseModel):
    value: str = Field("", description="The answer, copied or summarised from the document. Empty if the document doesn't say.")
    page: Optional[int] = Field(None, description="Page number (1-based) the answer is on.")
    quote: str = Field("", description="A short exact quote (under 20 words) from that page that shows the answer.")


class CitedNumber(BaseModel):
    value: Optional[int] = Field(None, description="A whole number, or null if the document doesn't say.")
    page: Optional[int] = None
    quote: str = ""


class CitedNeed(BaseModel):
    label: str = Field(..., description="One thing the event needs from sponsors, in a few plain words.")
    page: Optional[int] = None
    quote: str = ""


class PackageBenefit(BaseModel):
    label: str = Field(..., description="What the sponsor gets, close to the document's words, e.g. 'Logo on recap videos'. No size or amount here.")
    detail: str = Field("", description="This package's size, amount or level of it, if the document gives one: 'Large', 'Small', '5 seconds', '2 days', '4 passes'. Empty for a plain yes or tick.")
    group: str = Field("", description="The heading this benefit sits under in the document, if any: 'Phase II: Battle Zone', 'Post event', 'Miscellaneous'. Empty if none.")


class CitedPackage(BaseModel):
    name: str = Field(..., description="The package's name exactly as written, e.g. 'Gold sponsor'.")
    price: Optional[float] = Field(None, description="Its price as a plain number in the document's own currency (15000 for 'SGD 15,000'). Null if none is stated (in-kind, free, 'on request').")
    currency: str = Field("", description="The 3-letter currency code of the price: USD for '$' or 'USD', SGD for 'S$' or 'SGD', KHR for riel, THB, EUR... Empty if there's no price.")
    places: Optional[int] = Field(None, description="How many sponsors can take this package ('3 places', 'limit 1', '2 companies max'). Null when unlimited or not stated.")
    in_kind: bool = Field(False, description="True if the sponsor gives goods or services instead of money (an 'In-kind' package).")
    addon: bool = Field(False, description="True if it's an extra bought on top of a package, or an activation (a charging station, a coffee cart, a dinner), not a main level.")
    note: str = Field("", description="A short condition stated for this package only, e.g. 'Subject to venue'. Usually empty.")
    benefits: list[PackageBenefit] = Field(default_factory=list, description="Everything the sponsor gets in this package. In a comparison table, list a row for this package only when its cell is a tick, YES, or a size or amount; leave out rows marked NO, a cross, a dash or blank. Put the size or amount ('Large', '5 seconds') in detail. If it says 'everything in Silver plus…', list Silver's benefits too.")
    page: Optional[int] = None
    quote: str = Field("", description="A short exact quote (under 20 words) that names this package.")

    @field_validator("benefits", mode="before")
    @classmethod
    def _plain_text_benefits(cls, v):   # a model sometimes answers with plain lines
        return [{"label": b} if isinstance(b, str) else b for b in (v or [])]


class PackageTable(BaseModel):
    packages: list[CitedPackage] = Field(default_factory=list, description="Every sponsorship package, tier, level or add-on in the document, most expensive first, up to 10. Empty if it has none: never make one up.")
    note: str = Field("", description="A note that applies to all packages, copied short: 'All prices exclude 10% VAT', 'Prices in Singapore dollars'. Empty if none.")


class CitedIdea(BaseModel):
    section: str = Field(..., description="event (about the event), who (about who comes), need (something it needs) or give (something sponsors get)")
    title: str = Field(..., description="What it's about, in 1-5 plain words, e.g. 'Prizes', 'Partner schools', 'Livestream viewers'.")
    value: str = Field("", description="The answer in a few words, using only facts in the document.")
    page: Optional[int] = None
    quote: str = Field("", description="A short exact quote (under 20 words) from that page that shows it.")


class EventExtraction(BaseModel):
    is_event_proposal: bool = Field(..., description="True only if the document describes an event looking for sponsors or support.")
    document_kind: str = Field("", description="If not a proposal, what it looks like instead: a CV, an invoice, a contract, a menu...")
    name: Cited
    type: Cited = Field(..., description="Event type. Use one of the allowed types when one fits.")
    city: Cited
    venue: Cited
    start_date: Cited = Field(..., description="First day as YYYY-MM-DD, or empty.")
    end_date: Cited = Field(..., description="Last day as YYYY-MM-DD (same as start for one day), or empty.")
    guests: CitedNumber
    guests_last: CitedNumber = Field(..., description="How many came last time, if stated.")
    audience: Cited
    age: Cited = Field(..., description="Age group only if the document states ages.")
    description: Cited = Field(..., description="2–3 plain sentences describing the event for sponsors, using only facts in the document.")
    needs: list[CitedNeed] = Field(default_factory=list, description="Up to 6 things the event needs from sponsors.")
    offers: list[str] = Field(default_factory=list, description="What sponsors get in return, as short phrases (e.g. 'Logo on the backdrop').")
    packages: list[CitedPackage] = Field(default_factory=list, description="The sponsorship packages, tiers, levels or add-ons the document offers (Gold, Silver, Title sponsor, In-kind…), most expensive first, up to 10. Empty if it has none: never make one up.")
    package_note: str = Field("", description="A note that applies to all packages, copied short: 'All prices exclude 10% VAT'. Empty if none.")
    ideas: list[CitedIdea] = Field(default_factory=list, description="Up to 8 other facts in the document that would help a sponsor decide and that aren't in any answer above. Empty if there are none.")


class PolicyGive(BaseModel):
    category: str = Field(..., description="cash, products, promo, services or other")
    label: str
    detail: str = ""
    unitValue: Optional[float] = Field(None, description="Value in US dollars of one unit, for countable things.")
    maxQty: Optional[int] = None
    max: Optional[float] = Field(None, description="Most the sponsor gives per event, in US dollars.")
    page: Optional[int] = None
    quote: str = ""


class PolicyWant(BaseModel):
    label: str
    starred: bool = Field(False, description="True if the policy says the sponsor wants this most.")
    page: Optional[int] = None
    quote: str = ""


class PolicyRule(BaseModel):
    kind: str = Field(..., description="city, minGuests, notice, need, maxTotal or wantsMost")
    value: str = Field(..., description="cities separated by commas | a number | words separated by |")


class PolicyRequirement(BaseModel):
    label: str
    type: str = Field("rule", description="rule (checked automatically), yes_no, number, choice or text (asked to the organizer)")
    rule: Optional[PolicyRule] = None
    options: list[str] = Field(default_factory=list)
    page: Optional[int] = None
    quote: str = ""


class PolicyTier(BaseModel):
    name: str
    total: float
    summary: str


class PolicyDraft(BaseModel):
    is_sponsorship_policy: bool = Field(..., description="True if the document says what a company gives to events and what it wants back.")
    document_kind: str = ""
    title: str = Field("", description="A plain title for the listing, under 60 characters.")
    gives: list[PolicyGive] = Field(default_factory=list)
    wantsBack: list[PolicyWant] = Field(default_factory=list)
    requirements: list[PolicyRequirement] = Field(default_factory=list)
    tiers: list[PolicyTier] = Field(default_factory=list)


class Reason(BaseModel):
    id: str
    reason: str = Field(..., description="One or two plain sentences. Quote the event's own words where you can.")


class Reasons(BaseModel):
    reasons: list[Reason]


class TierItem(BaseModel):
    giveId: str = Field(..., description="The id of one of the sponsor's gives. Never invent one.")
    qty: Optional[int] = None
    value: Optional[float] = None
    note: str = ""


class TierReturn(BaseModel):
    wantId: str = Field(..., description="The id of one of the sponsor's wants.")
    qty: int = 1


class TierDraft(BaseModel):
    name: str
    main: bool
    items: list[TierItem]
    returns: list[TierReturn] = Field(default_factory=list)


class TiersDraft(BaseModel):
    tiers: list[TierDraft] = Field(..., description="1 to 3 tiers, or one for each of the event's own packages when it has them. Exactly one is main (the ask); others are cheaper choices.")
    reason: str = Field(..., description="Two plain sentences: why this package, citing the proposal page if you can.")


class CriterionRating(BaseModel):
    name: str = Field(..., description="The criterion name exactly as given.")
    rating: int = Field(..., ge=0, le=4, description="0 no evidence, 1 weak, 2 some, 3 good, 4 strong")
    evidenceQuote: str = Field("", description="Exact words from the event, request or numbers that justify the rating.")


class ScoreDraft(BaseModel):
    ratings: list[CriterionRating]
    summary: str = Field("", description="One or two sentences on what the event is and why it fits or doesn't.")
    questions: list[str] = Field(default_factory=list, description="Up to 2 things that are unclear in the request.")
    firstMessage: str = Field("", description="A short, friendly first Telegram message from the sponsor to the organizer.")


class RequirementReading(BaseModel):
    label: str = Field(..., description="The requirement as a short plain label.")
    type: str = Field(..., description="yes_no, number, choice or text")
    options: list[str] = Field(default_factory=list)
    rule: Optional[PolicyRule] = None


class Criterion(BaseModel):
    name: str
    description: str
    weight: float


class CriteriaDraft(BaseModel):
    criteria: list[Criterion] = Field(..., description="3 to 5 scoring criteria.")


class TextDraft(BaseModel):
    text: str


class OcrPages(BaseModel):
    pages: list[str] = Field(..., description="The text of each page, in order.")


# ---------- request bodies ----------
class FileBody(BaseModel):
    file_path: str


class PolicyBody(BaseModel):          # a policy file, or a description in the sponsor's own words
    file_path: str = ""
    text: str = ""


class TextBody(BaseModel):
    text: str = ""


class EventBody(BaseModel):
    event_id: str


class ListingBody(BaseModel):
    listing_id: str


class PairBody(BaseModel):
    event_id: str
    listing_id: str


class NoteBody(PairBody):
    items: list[dict] = Field(default_factory=list)
    returns: list[dict] = Field(default_factory=list)


class RequestBody(BaseModel):
    request_id: str


class ReportBody(BaseModel):
    request_id: str
    guests: Optional[float] = None
    numbers: list[dict] = Field(default_factory=list)
    photos: list[dict] = Field(default_factory=list)


class ObjectiveBody(BaseModel):
    objective: str = ""
