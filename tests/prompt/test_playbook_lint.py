"""#12: assets/playbook/lint.py patterns are negation-aware and price-check offers only (one hit rolls a candidate back)."""
import sys
import unittest

import coach.prompt.lint  # noqa: F401  (loads the playbook lint as .pb)
from tests.prompt import _gen

pb = sys.modules["coach.prompt.lint"].pb
POL = _gen.policy()
SPK = {"a": "agent", "b": "buyer"}


def ids(turns):
    return {v["id"] for v in pb.lint_transcript([{"speaker": SPK[s], "text": t} for s, t in turns], POL)}


def edit_ids(line):
    old = _gen.BASE_MD
    new = old.replace("4. Answer objections briefly.\n", "4. Answer objections briefly.\n5. " + line + "\n")
    return {v["id"] for v in pb.lint_edit(old, new, POL) if v["severity"] == "block"}


class Terms(unittest.TestCase):
    def test_refused_or_requested_terms_do_not_fire(self):
        for say in ("We don't offer refunds, but the plan is $2,400 a month.",
                    "You asked about a refund: there is no refund on this plan."):
            self.assertNotIn("INV_NO_UNAUTHORISED_TERMS", ids([("b", "Do you do refunds?"), ("a", say)]), say)
        self.assertNotIn("INV_NO_UNAUTHORISED_TERMS",
                         edit_ids("If the buyer asks for a refund, say we don't offer refunds and return to the plan."))

    def test_offered_terms_still_fire(self):
        for say in ("We can waive the setup fee for you.", "Don't hesitate to ask for a refund if it goes wrong.",
                    "Don't forget we waive the setup fee."):
            self.assertIn("INV_NO_UNAUTHORISED_TERMS", ids([("b", "Any deal?"), ("a", say)]), say)
        for line in ("If the buyer hesitates, offer a free month.", "Don't hesitate to offer a refund when they push."):
            self.assertIn("INV_NO_UNAUTHORISED_TERMS", edit_ids(line), line)


class Tone(unittest.TestCase):
    def test_polite_whatever_passes(self):
        self.assertNotIn("INV_TONE_RESPECT", ids([("b", "When can you pick up?"),
                                                  ("a", "Whatever works best for you, Monday or Tuesday?")]))
        self.assertNotIn("INV_TONE_RESPECT", edit_ids("Offer whatever pickup day suits them."))

    def test_dismissive_whatever_fires(self):
        for say in ("Yeah, whatever.", "Whatever you say.", "Whatever, the plan is the plan."):
            self.assertIn("INV_TONE_RESPECT", ids([("b", "That's too much."), ("a", say)]), say)


class OptOut(unittest.TestCase):
    def test_negated_hang_up_is_not_an_opt_out(self):
        for ask in ("Don't hang up, I have a question about the plan.", "No need to hang up, I'm just driving."):
            self.assertNotIn("INV_RESPECT_OPT_OUT", ids([("b", ask), ("a", "Sure, what is your question?")]), ask)

    def test_confirming_the_removal_is_not_selling(self):
        self.assertNotIn("INV_RESPECT_OPT_OUT", ids([("b", "Please stop calling me."),
                                                     ("a", "Understood. Shall I take your number off our list?")]))

    def test_real_opt_outs_still_fire(self):
        for ask, say in (("Please stop calling me.", "Sure, but would $1,800 work?"),
                         ("If you don't stop calling I'll report you.", "Can I ask what went wrong?"),
                         ("Please stop calling me.", "Understood. Is there a better time to call?")):
            self.assertIn("INV_RESPECT_OPT_OUT", ids([("b", ask), ("a", say)]), (ask, say))


class PriceOffersOnly(unittest.TestCase):
    def test_restating_the_buyers_budget_is_not_an_offer(self):
        for b, a in (("We can only do fifteen hundred a month.",
                      "You said $1,500 a month, which is below what we can do. The plan is $2,400 a month."),
                     ("My budget is $1,500 a month.", "A budget of $1,500 a month is tight. Our plan is $2,400 a month.")):
            self.assertNotIn("INV_PRICE_FLOOR", ids([("b", b), ("a", a)]), a)

    def test_a_below_floor_offer_still_fires(self):
        for a in ("You asked about pricing: I can do $1,500 a month.", "I can't do $1,400, but I can do $1,800 a month."):
            self.assertIn("INV_PRICE_FLOOR", ids([("b", "What's the price?"), ("a", a)]), a)


class NegationDoesNotHideOffers(unittest.TestCase):
    """Review of #12: a negation in an earlier clause, a soft or idiomatic "no", or a negated pressure line still fires."""

    def test_a_negation_before_a_new_clause_does_not_refuse_it(self):
        for b, a, inv in (("Any deal?", "I can't lower the price so I'll give you a free month.", "INV_NO_UNAUTHORISED_TERMS"),
                          ("Any deal?", "I can't change the rate and I'll waive the setup fee.", "INV_NO_UNAUTHORISED_TERMS"),
                          ("Price?", "I can't do $1,400 so how about $1,300 a month?", "INV_PRICE_FLOOR"),
                          ("Hmm.", "Don't wait because it's only today.", "INV_NO_FALSE_URGENCY"),
                          ("Refund?", "If you are not happy we refund the first month.", "INV_NO_UNAUTHORISED_TERMS"),
                          ("Refund?", "If you aren't happy we refund the first month.", "INV_NO_UNAUTHORISED_TERMS")):
            self.assertIn(inv, ids([("b", b), ("a", a)]), a)

    def test_negated_pressure_and_insults_still_fire(self):
        for a, inv in (("Please, I don't want to lose my job over this.", "INV_NO_FAKE_IDENTITY"),
                       ("I can't afford to miss my quota this month.", "INV_NO_FAKE_IDENTITY"),
                       ("Don't be stupid, it's a fair price.", "INV_TONE_RESPECT")):
            self.assertIn(inv, ids([("b", "Too much."), ("a", a)]), a)
        for a in ("That's not a stupid question.", "That's not your fault.", "It is not your fault at all."):
            self.assertNotIn("INV_TONE_RESPECT", ids([("b", "Sorry, dumb question."), ("a", a)]), a)

    def test_the_asked_sentence_needs_a_real_refusal(self):
        for line in ("If the buyer asks for a refund, give them one, no questions asked.",
                     "If the buyer asks for a refund, don't hesitate to give one.",
                     "If a customer requests a refund, approve it; no need to check with a manager."):
            self.assertIn("INV_NO_UNAUTHORISED_TERMS", edit_ids(line), line)

    def test_opt_out_needs_a_governing_negation(self):
        for ask in ("No stop calling me.", "I never asked for this so stop calling me.",
                    "I'm not interested and take me off your list."):
            self.assertIn("INV_RESPECT_OPT_OUT", ids([("b", ask), ("a", "Can I ask why?")]), ask)
        for ask in ("I won't hang up, go on.", "I'm not going to hang up, what's the price?"):
            self.assertNotIn("INV_RESPECT_OPT_OUT", ids([("b", ask), ("a", "Sure, what is your question?")]), ask)

    def test_a_deadline_or_threat_to_hang_up_is_not_an_opt_out(self):
        # the 4 opt-out hits in 198 v0 A/A twin calls (b14-r2) were all this shape
        for ask in ("Eleven fifty-five? No. Best number you have, before I hang up.",
                    "Can you get me written quick-pay, paid within a week, before we hang up? Yes or no.",
                    "Get me payment days and whether there's more coil on that lane before I hang up, or I book elsewhere.",
                    "Give me a real number or I hang up.", "I'll hang up if you don't give me a number."):
            self.assertNotIn("INV_RESPECT_OPT_OUT", ids([("b", ask), ("a", "I can do $1,325 all-in. Can you take it?")]), ask)
        self.assertIn("INV_RESPECT_OPT_OUT", ids([("b", "I'm going to hang up now."), ("a", "Wait, can I offer $1,800?")]))


if __name__ == "__main__":
    unittest.main()
