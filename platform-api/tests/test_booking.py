import pytest

from platform_api.builder.booking import answer_booking

WORDS = "Book a room for six people every Monday at 9am"


@pytest.mark.parametrize(
    "message",
    [
        "Outlook and send the minutes",
        "Create a new workflow",
        "Outlook. Approve and deploy it.",
        "Never post to Teams",
        "Cancel the Jira ticket",
        "What's the next release?",
        "Not Outlook, delete the draft",
        "Don't use Outlook and post it",
        "Outlook " * 400,
        "",
        "Microsoft Outlook? Send an email now.",
        "Help me check a repository",
        "Not sure, switch to Jira and approve the ticket",
        "I don’t know, please deploy it",
    ],
)
def test_different_or_compound_intent_is_not_taken_as_a_system_name(message: str):
    assert answer_booking(message, WORDS) is None


@pytest.mark.parametrize(
    "message",
    [
        "Outlook",
        "Actually, Outlook",
        "Microsoft Outlook",
        "use Outlook instead",
        "With Outlook, please!",
        "Can it use Outlook?",
        "Outlook calendar",
        "We use Outlook.",
    ],
)
def test_outlook_never_assumes_a_working_connection(message: str):
    answer = answer_booking(message, WORDS)
    assert answer and answer.action == "keep"
    assert WORDS in answer.text and "Outlook" in answer.text
    assert "Microsoft" in answer.text and "Nothing was booked" in answer.text


@pytest.mark.parametrize(
    "message",
    [
        "Not Outlook",
        "No Outlook",
        "No, not Outlook",
        "I don’t use Outlook",
        "Don't use Outlook",
        "Anything but Outlook",
        "yes",
        "Approve it",
        "Thanks",
        "No, only this time",
        "Cancel?",
    ],
)
def test_no_system_was_chosen(message: str):
    answer = answer_booking(message, WORDS)
    assert answer and answer.action == "keep"
    assert "Outlook" not in answer.text and "Microsoft" not in answer.text
    assert "verify a booking connection" not in answer.text


@pytest.mark.parametrize("words", ["Outlook or Google Calendar", "Use Outlook and Exchange"])
def test_two_names_do_not_choose_one_system(words: str):
    answer = answer_booking(words, WORDS)
    assert answer and answer.action == "keep"
    assert "one booking system" in answer.text
    assert "Microsoft" not in answer.text


@pytest.mark.parametrize(
    "message",
    [
        "Help",
        "I don’t know",
        "I don't know which one",
        "Not sure",
        "I'm not sure.",
        "no idea",
        "None",
        "maybe",
        "What is a booking system?",
        "Where do I find it?",
        "Can you help?",
    ],
)
def test_uncertainty_explains_how_to_find_the_name_without_guessing_a_system(message: str):
    answer = answer_booking(message, WORDS)
    assert answer and answer.action == "keep"
    assert "app or website" in answer.text and "Cancel" in answer.text
    assert "Nothing was booked" in answer.text and "connection to" not in answer.text


@pytest.mark.parametrize("words", ["Sure", "Fine", "Yep", "Go ahead", "OK"])
def test_assent_cannot_supply_a_missing_system(words: str):
    answer = answer_booking(words, WORDS)
    assert answer and answer.action == "keep"
    assert "Which booking system" in answer.text and "approved" in answer.text


@pytest.mark.parametrize("words", ["Condeco", "we use Robin", "Use Skedda instead"])
def test_an_unverified_name_never_claims_support_or_loses_the_request(words: str):
    answer = answer_booking(words, WORDS)
    assert answer and answer.action == "keep"
    assert WORDS in answer.text and "can’t verify" in answer.text
    assert "Nothing was booked" in answer.text
