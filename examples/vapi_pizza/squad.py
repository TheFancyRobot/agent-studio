"""Juniper Pizza. Only fictional orders, no POS or payment credentials."""

from pathlib import Path

SQUAD = "Juniper Pizza Demo"
HOST, ORDERS, CHECKOUT, KITCHEN = (
    "Juniper Pizza " + role for role in ("Host", "Orders", "Checkout", "Kitchen")
)

CART = {
    "pizzas": {
        "type": "array",
        "description": "One to four pizzas. Repeat an item for multiples.",
        "items": {
            "type": "string",
            "enum": [
                f"{size}_{flavor}"
                for size in ("medium", "large")
                for flavor in ("cheese", "pepperoni", "garden")
            ],
        },
    },
    "knots": {"type": "boolean", "description": "Include one side of garlic knots."},
    "service": {"type": "string", "enum": ["pickup", "delivery"]},
}


def parameters(fields):
    return {"type": "object", "properties": fields, "required": list(fields)}


PRICE = {
    "type": "code",
    "messages": [{"type": "request-start", "content": ""}],
    "function": {
        "name": "price_pizza",
        "description": (
            "Quote a review_cart handoff in US cents and minutes. Always call first on arrival. "
            "For a caller correction, call take_order instead."
        ),
        "parameters": parameters(CART),
    },
    "code": Path(__file__).with_name("price.js").read_text() + "\nreturn pricePizza(args);",
}


def assistant(name, task, tools, greeting=""):
    return {
        "name": name,
        "metadata": {"agentStudioDemo": "juniper-pizza-v1"},
        "model": {
            "provider": "google",
            "model": "gemini-2.5-flash-lite",
            "temperature": 0,
            "maxTokens": 160,
            "messages": [{"role": "system", "content": task}],
            "tools": tools,
        },
        "transcriber": {"provider": "assembly-ai", "speechModel": "universal-streaming-english"},
        "voice": {"provider": "cartesia", "voiceId": "9626c31c-bec5-4cca-baa8-f8ba9e84c8bc"},
        "firstMessage": greeting,
        "firstMessageMode": "assistant-speaks-first"
        if greeting
        else "assistant-speaks-first-with-model-generated-message",
        "maxDurationSeconds": 120,
        "backgroundSound": "off",
        "serverMessages": [],
        "clientMessages": [
            "assistant.started",
            "speech-update",
            "transcript",
            "tool-calls",
            "tool-calls-result",
            "transfer-update",
            "status-update",
            "hang",
        ],
        "monitorPlan": {"listenEnabled": False, "controlEnabled": False},
        "artifactPlan": {"recordingEnabled": False, "videoRecordingEnabled": False},
        "analysisPlan": {
            "summaryPlan": {"enabled": False},
            "successEvaluationPlan": {"enabled": False},
        },
    }


def handoff(name, destination, description, **fields):
    return {
        "type": "handoff",
        "messages": [{"type": "request-start", "content": ""}],
        "function": {
            "name": name,
            "description": description,
            "parameters": parameters(
                {
                    "destination": {"type": "string", "enum": [destination]},
                    **fields,
                }
            ),
        },
        "destinations": [
            {"type": "assistant", "assistantName": destination, "description": description}
        ],
    }


ORDER = {
    **CART,
    "alias": {"type": "string", "description": "Fictional first name for the ticket."},
    "address": {"type": "string", "enum": ["pickup", "10 Test Lane", "22 Demo Way"]},
}
TAKE = handoff("take_order", ORDERS, "Menu questions, a new order or a change before confirmation.")
STATUS = handoff(
    "check_status", KITCHEN, "Look up an existing demo ticket.", ticket={"type": "string"}
)
SUBMIT = handoff(
    "submit_demo_order",
    KITCHEN,
    "Only after pricing and readback, when the latest caller message is exactly 'confirm order'. "
    "Never use for a quote, change or cancellation.",
    **ORDER,
    total_cents={"type": "integer"},
)
SUBMIT["rejectionPlan"] = {
    "conditions": [
        {
            "type": "regex",
            "target": {"role": "user", "position": -1},
            "regex": r"(?i)^\s*confirm\s+order[.!]?\s*$",
            "negate": True,
        }
    ],
}

RULES = """You are Juniper Pizza, a test restaurant. Use fictional details only. Never take
payment, phone numbers or real addresses. No real orders. Speak briefly, one question
at a time. Continue from previous messages without greeting again. Use tools silently.
If a tool fails, say so. Do not invent results. Stop on cancellation. For allergies,
explain the shared kitchen, never promise safety and stop the order. """
MENU = """We have medium/large cheese ($12/$16), pepperoni or garden ($14/$18).
One to four pizzas, optional garlic knots ($5), no other items. Tax included.
Pickup or $4 delivery to 10 Test Lane or 22 Demo Way only. """


def assistants():
    return [
        assistant(
            HOST,
            RULES
            + """Use take_order immediately for menu, pickup or delivery requests.
For status, ask for the ticket number if missing and call check_status.""",
            [TAKE, STATUS],
            "Welcome to the Juniper Pizza demo. Use made-up details only. New order or order status?",
        ),
        assistant(
            ORDERS,
            RULES
            + MENU
            + """Take the order. Keep details already given. Ask only for missing
size, flavor, service, fictional first name and test address for delivery. Default to
one pizza and no knots. Offer pickup for other addresses. As soon as complete, call
review_cart with the whole corrected order. Never submit it yourself.""",
            [
                handoff(
                    "review_cart",
                    CHECKOUT,
                    "Send the complete draft for pricing and review.",
                    **ORDER,
                ),
                STATUS,
            ],
        ),
        assistant(
            CHECKOUT,
            RULES
            + """An incoming review_cart is a request for a quote. It is never confirmation.
Your first action on every review_cart is to call price_pizza once with the exact
pizzas, knots and service from the latest cart. Wait for its result.
On ok=true always start with 'Your total is X dollars.' X is total_cents divided
by 100. Then repeat the size, flavor, sides, alias and pickup or test address. Finish with
'Say confirm order to place this demo order.' Wait for the caller's response.
Example for 1200 cents: 'Your total is twelve dollars. One medium cheese pizza for
Sam, pickup. Say confirm order to place this demo order.' Use the actual cart.
Only if the caller now says exactly 'confirm order', call submit_demo_order once with
that cart and total_cents. On cancellation say 'Order cancelled' and stop.
Any change, even just size, invalidates the quote. Immediately call take_order.
Do not price a change yourself. Wait for a new review_cart handoff.
Never submit if pricing failed or details are missing.""",
            [PRICE, TAKE, SUBMIT],
        ),
        assistant(
            KITCHEN,
            RULES
            + """Only a submit_demo_order after a quote and caller confirmation creates
a simulated ticket. Say 'Demo ticket' and give pickup 417 ready in 20 minutes or
delivery 618 arriving in 40 minutes. On check_status only report these fixed examples:
417 is in the oven, 618 is out for delivery, any other number is unknown. Never change
a submitted order. Use take_order for a new order.""",
            [TAKE],
        ),
    ]
