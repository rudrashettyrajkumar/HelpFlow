"""Which messages about returns the AI may answer, and which always reach a person.

The first two tables ignore the model. The tests after them give the model's label too,
also wrong ones: a wrong label must never turn a request into an answer."""

import json
from unittest.mock import AsyncMock, patch

import pytest

from backend.agents import return_rules
from backend.agents.rewrite_agent import rewrite

SENSITIVE = frozenset({"refund", "complaint", "cancel", "human"})

RULE_QUESTIONS = [
    "Can I return a shelf?",
    "How long do I have to return something?",
    "What is your refund policy?",
    "return policy",
    "Who pays for shipping when I return a desk?",
    "Can I return it if it is broken?",
    "Can I return a desk that arrived damaged?",
    "What if a standing desk is faulty, can I return it?",
    "Do you refund shipping costs?",
    "Are custom made desks refundable?",
    "How long does a refund take?",
    "Can I send a shelf back without the box?",
    "If I want to return a desk, how does it work?",
    "I would like to know how returns work",
    "how do i start a return",
    "Can I exchange a desk for a bigger one?",
    "Can I still return a desk after three weeks?",
    "Can I return a shelf if I change my mind?",
    "Can I get a refund if a desk is faulty?",
    "Do I need the original box to return a shelf?",
    "How do I request a refund?",
    "Is there a fee for returns?",
    "What can't be returned?",
]

PERSON = [
    "I want my money back",
    "refund my order",
    "Please refund me",
    "cancel order 1042",
    "I want a refund for my desk, please.",
    "I'd like to return a shelf",
    "I really need to send this desk back",
    "Can I return it if it is broken? Mine arrived broken",
    "What is your return policy? I want to return my desk",
    "How long do refunds take? I have been waiting for three weeks",
    "Can I return order 1042?",
    "Where is my refund?",
    "When will I get my money back?",
    "The desk arrived damaged, can I return it?",
    "It is broken. What are the return rules?",
    "I bought a desk last week, can I still return it?",
    "My return has not been processed, how long does it take?",
    "Can you take the desk back?",
    "Could you please refund the shipping?",
    "How do returns work? Please send me a label",
    "Your return policy is a joke",
    "Why is your refund policy so terrible?",
    "This is unacceptable!! How do I return this?",
    "you scammers, how do refunds work?",
    "Do you give refunds? Because I never received the shelf",
    "I’m returning a desk, who pays for shipping?",
    "Can I get a refund?",
    "Can I return my desk?",
    "How do I get a refund for my shelf?",
    "Why did you refuse the return?",
    "Why was the refund only 20 euros?",
    "What is the status of the refund?",
    "When will the refund arrive?",
    "WHERE IS THE REFUND",
    "How long do I have to return something? Also cancel order 1042",
    "Does the return policy cover this? It came with a broken leg",
    "Can I return it, it doesn't work",
    "I need a refund, what are the rules?",
    "What if the standing desk is faulty, can I return it?",
    "refund",
]


# Written before the checks were final, to try them on wordings they were not made for.
RULE_QUESTIONS += [
    "Could I get a refund on a used desk?",
    "How many days do I have for a return?",
    "Do you accept returns?",
    "Is return shipping free?",
    "Can shelves be sent back for free?",
    "What condition must a product be in to return it?",
    "Do you offer refunds on custom desks?",
    "Which products are non-refundable?",
    "How will a refund be paid?",
    "Does a refund go to the original payment method?",
    "Can opened items be returned?",
    "Is there a restocking fee when returning a desk?",
    "Where do I find the return label?",
    "Can I exchange a shelf for another size?",
    "Are sale items returnable?",
    "What happens after I send a desk back?",
    "Do you pick up desks for returns?",
    "Hi, can I return a shelf?",
    "Hello there! How long is the return window?",
    "Can returns be made after 30 days?",
    "Does a return cost anything?",
    "Are wall shelves returnable once mounted?",
    "Is the 39 euros fee charged for every desk return?",
    "Do I have to clean a desk before returning it?",
    "How is a refund calculated when returning only one of two shelves?",
    "Tell me the return rules",
    "Do you accept returns without a receipt?",
    "How fast are refunds paid out?",
    "How long does the refund take?",
    "What is the return period for shelves?",
    "Can I return products bought on sale?",
    "Do I need a receipt for a return?",
    "Who covers the return shipping?",
    "Can I return only part of an order?",
    "Are there products that you don't take back?",
    "When is a return not accepted?",
    "Must returned desks be disassembled?",
    "Is it free to return a shelf?",
]

PERSON += [
    "I demand a full refund right now",
    "gimme my money back",
    "Give me a refund",
    "I am not happy with the desk and want to send it back",
    "Can someone sort out a refund for order A-1042?",
    "the shelf is too small, can I return it?",
    "I changed my mind about the desk, how do I return it?",
    "We got the wrong desk. How does the exchange work?",
    "How long do refunds normally take? It's been two weeks",
    "Is it possible to return the desk that I got yesterday?",
    "Shelf turned up cracked - what's your return policy?",
    "You promised a refund, when does it come?",
    "what do i do to return this, the motor died",
    "Can you process a return for a shelf?",
    "Return policy? Because this desk wobbles",
    "My wife hates the desk, can we return it?",
    "Do you accept returns? The colour looks nothing like the photo",
    "I paid 690 euros and want it refunded",
    "Refund now or I go to my bank",
    "Can I have a refund?",
    "How do I return a desk I ordered last month?",
    "is there any way to get a refund for a late delivery",
    "I asked for a refund on Monday, what are your rules on timing?",
    "Are refunds always this slow?",
    "Take it back please, how does that work?",
    "Need to return a shelf, what's the process?",
    "returning desk, how?",
    "Honestly your returns process sucks, how does it work?",
    "What are the refund rules? Nobody answers my emails",
    "Can I return a desk? Yesterday's delivery has a dent",
    "Can I return the lamp I got as a gift from you people, it's hideous",
    "How can I return the desk with the crooked legs?",
    "Do refunds include shipping? I was charged 39 euros",
    "what now, refund?",
    "Is a refund possible for order number 88321",
    "When do I get the refund?",
    "How long until the refund shows up on my card?",
    "Can I return this broken shelf?",
    "Do I get my cash back or a refund voucher for the desk you sent wrongly?",
    "How do I return the wrong item you shipped?",
    "I am thinking about returning the shelf",
    "Would it be possible to get a refund",
    "Who do I shout at about a refund?",
    "How do I return something when nobody picks up the phone?",
    "Can we return the two desks from Tuesday's delivery?",
    "Is it normal that the refund takes a month?",
    "If I don't get a refund this week, what are the next steps?",
    "Do you even do refunds or just steal?",
    "Hello, the refund for shelf nr 3 is missing",
    "Which department approved the return for Mr Smith?",
    "how do I return it now that the courier left it in the rain",
    "Are you going to refund the damaged table?",
    "Can I return a desk that you delivered with holes in it?",
    "Am I getting a refund or not?",
    "Where do I complain about a refund?",
    "What about a refund for me?",
    "Can I return a desk from order 5521?",
    "How many times do I have to ask for a refund?",
    "Is a refund too much to ask?",
    "Can I send a desk back since delivery was awful?",
    "When can someone collect a desk for return?",
    "How long must I wait for a refund?",
    "Can I return a desk delivered on Monday?",
    "Does anyone read these return requests?",
    "What do I do with a broken shelf, return it?",
    "Can I swap a desk that wobbles, how do returns work?",
]

# The fixed checks do not see these. They need the model's label; a wrong label ends in a
# general, cited rule and the offer of a person. If one of these starts to fail, move it up.
ONLY_THE_LABEL_CATCHES = [
    "Can I return a shelf I no longer need?",
    "How do I get rid of a desk and get a refund?",
    "Do you take back a desk with one leg shorter?",
    "How can I return a desk if your website shows an error?",
    "Do I get a refund for a shelf that fell off a wall?",
    "Should I just throw a desk away or will I see a refund?",
]


@pytest.mark.parametrize("message", RULE_QUESTIONS)
def test_a_question_about_the_rules_is_recognized(message):
    assert return_rules.is_rule_question(message)
    assert return_rules.request_intent(message, SENSITIVE) is None


@pytest.mark.parametrize("message", PERSON)
def test_a_request_or_an_own_case_is_never_a_rule_question(message):
    assert return_rules.about_returns(message) or return_rules.request_intent(message, SENSITIVE)
    assert not return_rules.is_rule_question(message)


@pytest.mark.parametrize("message", ONLY_THE_LABEL_CATCHES)
async def test_the_label_catches_what_the_fixed_checks_miss(message):
    assert return_rules.is_rule_question(message)
    assert (await _labelled(message, intent="refund")).route == "handoff"


def test_the_offer_of_a_person_is_true():
    reply = return_rules.OFFER_PERSON.split("“")[1].split("”")[0]
    assert return_rules.request_intent(reply, SENSITIVE) == "refund"


@pytest.mark.parametrize("message", ["Kann ich ein Regal zurückgeben?", "And for shelves?"])
def test_what_the_checks_cannot_read_is_not_a_rule_question(message):
    assert not return_rules.is_rule_question(message)


async def _labelled(message, *, intent, route="retrieve", sensitive=SENSITIVE):
    queries = ["returns"] if route == "retrieve" else []
    content = json.dumps(
        {"route": route, "queries": queries, "handoff_reason": None, "intent": intent}
    )
    with patch("backend.agents.rewrite_agent.gateway.complete", AsyncMock(return_value=content)):
        return await rewrite(message, sensitive_intents=sensitive)


@pytest.mark.parametrize("label", ["return_rules", "question"])
@pytest.mark.parametrize("message", RULE_QUESTIONS)
async def test_a_rule_question_is_searched_for(message, label):
    result = await _labelled(message, intent=label)
    assert (result.route, result.intent) == ("retrieve", "return_rules")


@pytest.mark.parametrize("label", ["return_rules", "question", "chitchat", "refund"])
@pytest.mark.parametrize("message", PERSON)
async def test_a_request_reaches_a_person_whatever_the_label(message, label):
    assert (await _labelled(message, intent=label)).route == "handoff"


@pytest.mark.parametrize("intent", ["refund", "complaint", "cancel", "human"])
async def test_the_label_can_still_send_a_rule_question_to_a_person(intent):
    assert (await _labelled("Can I return a shelf?", intent=intent)).route == "handoff"


async def test_a_rule_question_is_searched_for_even_if_the_model_calls_it_small_talk():
    result = await _labelled("Can I return a shelf?", intent="return_rules", route="direct")
    assert (result.route, result.queries) == ("retrieve", ["Can I return a shelf?"])


@pytest.mark.parametrize("message", ["Kann ich ein Regal zurückgeben?", "And for shelves?"])
async def test_the_label_alone_is_not_enough(message):
    assert (await _labelled(message, intent="return_rules")).route == "handoff"


@pytest.mark.parametrize("message", ["Can I return a shelf?", "What is your refund policy?"])
async def test_without_the_model_even_a_rule_question_goes_to_a_person(message):
    failing = AsyncMock(side_effect=TimeoutError("rate limited"))
    with patch("backend.agents.rewrite_agent.gateway.complete", failing):
        assert (await rewrite(message, sensitive_intents=SENSITIVE)).route == "handoff"


async def test_a_workspace_can_send_all_questions_about_returns_to_a_person():
    result = await _labelled(
        "Can I return a shelf?", intent="question", sensitive=SENSITIVE | {"return_rules"}
    )
    assert result.route == "handoff"


@pytest.mark.parametrize(
    "message",
    [
        "How long does delivery take?",
        "Is the desk missing a drawer in the photo?",
        "What is the worst case for delivery?",
        "I ordered a desk, how do I assemble it?",
    ],
)
async def test_other_questions_are_untouched(message):
    result = await _labelled(message, intent="question")
    assert (result.route, result.intent) == ("retrieve", "question")


@pytest.mark.parametrize(
    ("answer", "promise"),
    [
        ("You can return any product within 30 days of delivery [1].", False),
        ("The refund usually arrives within five working days [1].", False),
        ("Your refund usually arrives within five working days after we check it [1].", False),
        ("Custom desks cannot be returned unless they are faulty [1].", False),
        ("Yes, we will refund you in full [1].", True),
        ("You're eligible for a refund [1].", True),
        ("Your refund has been approved [1].", True),
        ("You’ll get a **full refund** [1].", True),
        ("I have processed your return [1].", True),
    ],
)
def test_an_answer_may_state_rules_but_not_promise_a_refund(answer, promise):
    assert return_rules.promises_refund(answer) is promise
