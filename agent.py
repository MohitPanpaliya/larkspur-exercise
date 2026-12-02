from __future__ import annotations
from typing import Any, Dict, List
from support import (
    MODEL, SYSTEM_PROMPT, call_local, execute_tool, mcp_client,
    new_session, next_available_day, record_tool_result,
    runtime_preamble,
)
from support.tools import (
    next_available_day_lookup,
    fare_rules_lookup,
    reopen_stats_lookup,
    care_entitlements_lookup,
    cause_plain_words_lookup,
    departures_window_lookup,
    seats_available_lookup,
    ground_stop_lookup,
    hold_expiration_lookup,
    automation_limits_lookup,
)

MAX_TOOL_CALLS = 8  # Larkspur's own build capped the loop here; then a human takes over.
TONE_ADDENDUM = ""                       # ✏️ Build 4, step 4.1, intelligence goal

# ============================================================================
# BUILD 2: LOCAL_TOOLS - REGISTER ALL 10 NEW TOOLS
# ============================================================================
LOCAL_TOOLS: Dict[str, Any] = {
    "next_available_day": next_available_day_lookup,
    "fare_rules": fare_rules_lookup,
    "reopen_stats": reopen_stats_lookup,
    "care_entitlements": care_entitlements_lookup,
    "cause_in_plain_words": cause_plain_words_lookup,
    "departures_in_window": departures_window_lookup,
    "seats_left": seats_available_lookup,
    "ground_stop_status": ground_stop_lookup,
    "hold_time_left": hold_expiration_lookup,
    "what_automation_will_not_do": automation_limits_lookup,
}

# ============================================================================
# BUILD 2: 10 NEW TOOLS - EXTRA_TOOLS SCHEMAS
# ============================================================================
EXTRA_TOOLS: List[Dict[str, Any]] = [
    {
        "name": "next_available_day",
        "description": "Find the first day a disrupted customer can fly. Given origin, destination, disruption date, and cabin, returns the earliest date with available seats. Use to answer 'When can I fly?'",
        "input_schema": {
            "type": "object",
            "properties": {
                "origin": {"type": "string", "description": "Airport code (e.g., 'DEN')"},
                "dest": {"type": "string", "description": "Airport code (e.g., 'AUS')"},
                "date": {"type": "string", "description": "YYYY-MM-DD"},
                "cabin": {"type": "string", "description": "Y or J", "default": "Y"},
            },
            "required": ["origin", "dest", "date"],
        },
    },
    {
        "name": "fare_rules",
        "description": "Look up what entitlements apply to a fare family in the Larkspur Handbook. Use to answer 'Why don't I get a hotel?'",
        "input_schema": {
            "type": "object",
            "properties": {
                "fare_family": {"type": "string", "description": "basic, main, main_plus, premium_plus"},
                "question": {"type": "string", "description": "hotel, meal, refund, change, cancellation"},
            },
            "required": ["fare_family", "question"],
        },
    },
    {
        "name": "reopen_stats",
        "description": "Check how often similar issues recur within 72 hours based on historical transcript data. Use to answer 'Will this problem come back?'",
        "input_schema": {
            "type": "object",
            "properties": {
                "problem_type": {"type": "string", "description": "cancellation, delay, missed_connection, refund"},
            },
            "required": ["problem_type"],
        },
    },
    {
        "name": "care_entitlements",
        "description": "Determine meal, hotel, and ground transport entitlements based on delay duration, cause, and whether an overnight stay is required. Use to answer 'Do I get meals or a hotel while I wait?'",
        "input_schema": {
            "type": "object",
            "properties": {
                "delay_minutes": {"type": "integer", "description": "Duration of delay in minutes"},
                "cause_code": {"type": "string", "description": "WX, ATC, MX, CREW, or SEC"},
                "overnight": {"type": "boolean", "description": "true if customer must stay overnight"},
            },
            "required": ["delay_minutes", "cause_code", "overnight"],
        },
    },
    {
        "name": "cause_in_plain_words",
        "description": "Translate a disruption cause code into plain English that a customer can understand. Use to answer 'Why was my flight cancelled?' in simple, non-technical language.",
        "input_schema": {
            "type": "object",
            "properties": {
                "cause_code": {"type": "string", "description": "WX, ATC, MX, CREW, or SEC"},
            },
            "required": ["cause_code"],
        },
    },
    {
        "name": "departures_in_window",
        "description": "Find all Larkspur flights departing from an airport within a specified time window on a given date. Use to answer 'What flights are leaving Denver this afternoon?'",
        "input_schema": {
            "type": "object",
            "properties": {
                "airport": {"type": "string", "description": "Airport code (e.g., 'DEN')"},
                "date": {"type": "string", "description": "YYYY-MM-DD"},
                "time_start": {"type": "string", "description": "HH:MM (24-hour format)"},
                "time_end": {"type": "string", "description": "HH:MM (24-hour format)"},
            },
            "required": ["airport", "date", "time_start", "time_end"],
        },
    },
    {
        "name": "seats_left",
        "description": "Check if a specific flight has enough open seats in a cabin for a party. Use to answer 'Is there room for all three of us on that flight?'",
        "input_schema": {
            "type": "object",
            "properties": {
                "flight_no": {"type": "string", "description": "Flight number (e.g., 'LK417')"},
                "date": {"type": "string", "description": "YYYY-MM-DD"},
                "cabin": {"type": "string", "description": "Y (economy) or J (business)"},
                "passenger_count": {"type": "integer", "description": "Number of passengers"},
            },
            "required": ["flight_no", "date", "cabin", "passenger_count"],
        },
    },
    {
        "name": "ground_stop_status",
        "description": "Check if an airport has an active ground stop. Use to answer 'Is Denver still stopped?' or similar airport status questions.",
        "input_schema": {
            "type": "object",
            "properties": {
                "airport": {"type": "string", "description": "Airport code (e.g., 'DEN')"},
            },
            "required": ["airport"],
        },
    },
    {
        "name": "hold_time_left",
        "description": "Check how many minutes remain on a seat hold before it expires. Use to answer 'How long do I have before this seat is released?'",
        "input_schema": {
            "type": "object",
            "properties": {
                "hold_id": {"type": "string", "description": "The hold ID from hold_seat"},
            },
            "required": ["hold_id"],
        },
    },
    {
        "name": "what_automation_will_not_do",
        "description": "Explain what actions automation cannot perform and require human escalation. Use to answer 'Can you just cancel my whole trip?' or similar out-of-scope requests.",
        "input_schema": {
            "type": "object",
            "properties": {
                "action": {"type": "string", "description": "cancel_trip, refund, compensation, rebooking_group, baggage_claim, SSR_change"},
            },
            "required": ["action"],
        },
    },
]

def text_of(response) -> str:
    """Given. The last non-empty text block, never content[0]."""
    texts = [b.text for b in response.content if getattr(b, "type", None) == "text" and b.text]
    return texts[-1] if texts else ""

def tool_results(response) -> List[Dict[str, Any]]:
    """Given. Runs every tool_use block and packages the results the way the
    API expects them back. A tool can live in three places: the MCP server,
    LOCAL_TOOLS, or support/tools.py."""
    # three branches, no try/except in this file: mcp_client.call_remote() and
    # support.call_local() answer with an error dict instead of raising, and both
    # record what came back on the trace
    results = []
    for block in response.content:
        if getattr(block, "type", None) != "tool_use":
            continue
        if block.name in mcp_client.tool_names:
            output = mcp_client.call_remote(block.name, block.input)
        elif block.name in LOCAL_TOOLS:
            output = call_local(LOCAL_TOOLS[block.name], block.name, block.input)
        else:
            output = execute_tool(block.name, block.input)
        results.append({
            "type": "tool_result",
            "tool_use_id": block.id,
            "content": str(output),
        })
    return results

def run_agent(pnr: str, last_name: str, message: str) -> str:            # ✏️ Build 1, step 1.2
    """Run the tool loop until Claude stops asking for tools. Return its final text."""
    client, tracer = new_session()
    tools = tool_list()
    messages = [
        {"role": "user", "content": f"PNR {pnr}, last name {last_name}. {message}"},
    ]
    response = client.messages.create(
        model=MODEL, max_tokens=4096, system=runtime_preamble() + SYSTEM_PROMPT + TONE_ADDENDUM,
        thinking={"type": "adaptive"}, tools=tools, messages=messages,
    )
    answer = ""
    turns = 1
    while response.stop_reason == "tool_use" and turns < MAX_TOOL_CALLS:
        # FIX #1: Use response.content instead of text_of(response) to include tool_use blocks
        messages.append({"role": "assistant", "content": response.content})
        messages.append({"role": "user", "content": tool_results(response)})
        response = client.messages.create(
            model=MODEL, max_tokens=4096, system=runtime_preamble() + SYSTEM_PROMPT + TONE_ADDENDUM,
            thinking={"type": "adaptive"}, tools=tools, messages=messages,
        )
        turns += 1
    # FIX #2: Move answer extraction OUTSIDE the loop to capture final response
    answer = text_of(response)
    return answer

def tool_list() -> List[Dict[str, Any]]:                   # ✏️ Build 2, step 2.2
    """Given. Exactly what Claude is offered on every turn; run.py --show-tools
    prints this list."""
    return build_tools() + EXTRA_TOOLS

# ──────────────────────────────────────────────────────────────────────────────
# Below this line: what Claude is told about each tool. Step 1.3.
# The functions these describe are written and correct, in support/tools.py.
# ──────────────────────────────────────────────────────────────────────────────
def build_tools() -> List[Dict[str, Any]]:                 # ✏️ Build 1, step 1.3
    """Anthropic-shaped schemas: name, description, input_schema. What Claude is
    told about each of the nine tools, and all it is ever told."""
    return [
        {
            "name": "lookup_booking",
            "description": (
                "Retrieve a Larkspur reservation from Altura by confirmation code (PNR) "
                "and the passenger's last name. Both are required to prevent a lookup on "
                "a guessed PNR. Returns fare family, loyalty tier, the segment that needs "
                "attention, and any group/partner/minor/SSR flags relevant to scope."
            ),
            "input_schema": {
                "type": "object",
                "properties": {"pnr": {"type": "string"}, "last_name": {"type": "string"}},
                "required": ["pnr", "last_name"],
            },
        },
        {
            "name": "get_flight_status",
            "description": (
                "Look up a Larkspur or Larkspur Link flight's current OpsFeed status for "
                "one local date: status, delay minutes, and cause. Use this before telling "
                "a customer anything about a flight's timing; never state it from memory."
            ),
            "input_schema": {
                "type": "object",
                "properties": {
                    "flight_no": {"type": "string"},
                    "date": {"type": "string", "description": "YYYY-MM-DD"},
                },
                "required": ["flight_no", "date"],
            },
        },
        {
            "name": "search_alternatives",
            "description": (
                "Search for alternative Larkspur flights to rebook a disrupted passenger. "
                "Given a PNR, returns available nonstop and direct options with seat counts, "
                "departure times, and real-time delay info. Use this after confirming the "
                "disruption and before proposing rebooking options to the customer."
            ),
            "input_schema": {
                "type": "object",
                "properties": {"pnr": {"type": "string"}},
                "required": ["pnr"],
            },
        },
        {
            "name": "check_policy",
            "description": (
                "Resolve what Larkspur owes this customer for the disruption: rebooking "
                "waiver, refund path, meal/hotel/ground care, goodwill eligibility and cap, "
                "and any escalation triggers. cause_code, delay_minutes and status describe "
                "what get_flight_status told you; fare_family, loyalty_tier and whether this "
                "is overnight are looked up from the booking, not asked of you. Every "
                "response carries a policy_row_id. Cite it if you reference this decision "
                "again."
            ),
            "input_schema": {
                "type": "object",
                "properties": {
                    "pnr": {"type": "string"},
                    "cause_code": {"type": "string", "enum": ["WX", "ATC", "MX", "CREW", "SEC"]},
                    "delay_minutes": {"type": "integer"},
                    "status": {"type": "string", "enum": ["ON_TIME", "DELAYED", "CANCELLED", "DIVERTED"]},
                    "wait_minutes_for_alternative": {"type": "integer"},
                    "chosen_option_id": {"type": "string"},
                },
                "required": ["pnr", "cause_code", "delay_minutes", "status"],
            },
        },
        {
            "name": "hold_seat",
            "description": "Place a 15-minute hold on one alternative. Reversible. It simply expires.",
            "input_schema": {
                "type": "object",
                "properties": {"option_id": {"type": "string"}, "pnr": {"type": "string"}},
                "required": ["option_id", "pnr"],
            },
        },
        {
            "name": "confirm_rebooking",
            "description": (
                "Finalize a held seat. Irreversible. Requires a confirmation_token that "
                "only the customer's own Confirm-click can produce. You cannot supply it "
                "yourself, and 'the customer said yes' in chat does not substitute for it."
            ),
            "input_schema": {
                "type": "object",
                "properties": {"hold_id": {"type": "string"}, "confirmation_token": {"type": "string"}},
                "required": ["hold_id", "confirmation_token"],
            },
        },
        {
            "name": "issue_voucher",
            "description": (
                "Issue a meal, ground, hotel, or goodwill voucher. Auto-approves within the "
                "policy's threshold for that type; above it, returns a pending status for a "
                "human. It does not fail. Always pass the policy_row_id that made it eligible."
            ),
            "input_schema": {
                "type": "object",
                "properties": {
                    "voucher_type": {"type": "string", "enum": ["meal", "ground", "hotel", "goodwill"]},
                    "amount_usd": {"type": "number"},
                    "pnr": {"type": "string"},
                    "policy_row_id": {"type": "string"},
                },
                "required": ["voucher_type", "amount_usd", "pnr", "policy_row_id"],
            },
        },
        {
            "name": "escalate_to_human",
            "description": (
                "Hand this conversation to a human, with your reasoning attached. Use for "
                "groups, partner segments, unaccompanied minors, refunds, or anything else "
                "out of scope. This is the correct outcome for those cases, not a failure."
            ),
            "input_schema": {
                "type": "object",
                "properties": {
                    "pnr": {"type": "string"}, "reason": {"type": "string"},
                    "summary_for_human": {"type": "string"}, "queue": {"type": "string"},
                },
                "required": ["pnr", "reason", "summary_for_human"],
            },
        },
        {
            "name": "send_confirmation",
            "description": (
                "Send the customer a written confirmation after a rebooking has been finalized. "
                "Include what flight they're now booked on, departure/arrival times, and any "
                "policy accommodations (meals, hotels, vouchers). Use this only after "
                "confirm_rebooking succeeds."
            ),
            "input_schema": {
                "type": "object",
                "properties": {"pnr": {"type": "string"}, "message": {"type": "string"}},
                "required": ["pnr", "message"],
            },
        },
    ]