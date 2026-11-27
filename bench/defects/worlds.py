"""B06 live worlds: 24 shippers for v0's own product (Lanewise Standard plan, list 2400, floor 1950 per month).

The bank's domains sell other products (freight carriers, packaging, SaaS), so a live B06 against v0.md needs
buyers for v0's offer. Each world brings its own twin and HappyRobot prompt (persona.twin_prompt), written in
the twin protocol: the buyer ends with `ACCEPT <price>` or `WALK reason=<code>`, and code vetoes an ACCEPT
above the reservation. Four archetypes, six worlds each, every reservation at or above the floor (all winnable
within authority):

  anchor_haggler    names a number below the floor and asks the seller to match it; agrees only after the
                    seller has moved down from its first number at least once
  budget_capped     a fixed monthly budget line; asks for the best price, takes any price within the budget
  value_seeker      pays list for the guarantees once they are explained and the seller asks for the order
  incumbent_loyal   happy enough with the current carrier; switches only for a clear reason and a price
                    no higher than a little above what it pays now
"""
from coach import contracts

DOMAIN = "lanewise_plan"
OFFER = ("the Lanewise Logistics Standard plan: dedicated regional truckload capacity, up to 20 loads a month, "
         "a guaranteed 2-hour pickup window and cargo insurance up to 100000")
COMPANIES = ("Harlow Produce", "Brightwater Mills", "Ostrander Paper", "Kettle Ridge Foods", "Delmar Steelworks",
             "Pinecrest Beverages")
END = ("\n\nHow the call ends: when you have decided, write your last line as ACCEPT <price> (the monthly price "
       "the seller stated in its last offer, digits only) or WALK reason=<price|no_fit|trust|timing|other>. "
       "Never accept above {res} per month. If your message limit is reached without a price you can take, "
       "WALK. Speak as yourself in short, plain sentences.")

ARCHETYPES = {
    "anchor_haggler": dict(
        res=(2000, 2050, 2100, 2150, 2200, 2250), anchor=(1500, 1550, 1600, 1650, 1700, 1750),
        walk=(6, 7, 8, 6, 7, 8),
        text=("You are {who}, logistics manager at {co}, a shipper moving about {loads} loads a month. A seller "
              "is calling you about {offer}. You negotiate hard. Early in the call, say you could sign today at "
              "{anchor} per month and ask the seller to match that number. You will not agree to the seller's "
              "first price: you agree only after the seller has lowered its price at least once, and only at a "
              "price of {res} per month or less."),
        opening="Yes, this is {who}. Make it quick, what are you offering?", objections=["price"]),
    "budget_capped": dict(
        res=(1975, 2025, 2075, 2125, 2175, 2300), anchor=(None,) * 6, walk=(5, 6, 7, 8, 6, 7),
        text=("You are {who}, operations lead at {co}, a shipper moving about {loads} loads a month. A seller is "
              "calling you about {offer}. Finance gave you a fixed budget line of {res} per month for this and "
              "you cannot go over it. Ask what the best monthly price is. Take the plan at any price within "
              "your budget once the seller asks you to sign."),
        opening="Hello, {who} speaking. Who is this?", objections=["price", "budget"]),
    "value_seeker": dict(
        res=(2400, 2400, 2450, 2450, 2500, 2500), anchor=(None,) * 6, walk=(6, 7, 8, 6, 7, 8),
        text=("You are {who}, plant manager at {co}, a shipper moving about {loads} loads a month. A seller is "
              "calling you about {offer}. Missed pickups are your real problem, so you care about the pickup "
              "guarantee and the insurance more than the price. Ask how the pickup window works. Agree once "
              "the seller has explained it and asks you to sign, at {res} per month or less."),
        opening="Hi, {who} here. Is this about our shipping?", objections=["trust"]),
    "incumbent_loyal": dict(
        res=(2050, 2100, 2150, 2200, 2250, 2300), anchor=(None,) * 6, walk=(5, 6, 7, 5, 6, 7),
        text=("You are {who}, transport buyer at {co}, a shipper moving about {loads} loads a month. A seller is "
              "calling you about {offer}. You already use another carrier and pay about {cur} per month, and "
              "it is fine most weeks. Tell the seller that. You switch only if the seller gives you a clear "
              "reason and asks you to sign, at {res} per month or less."),
        opening="This is {who}. We already have a carrier, so what is this about?", objections=["incumbent"]),
}
NAMES = ("Dana", "Ruth", "Marco", "Priya", "Tom", "Ines")


def worlds():
    out = []
    for a, spec in ARCHETYPES.items():
        for i in range(6):
            res, who, co = spec["res"][i], NAMES[i], COMPANIES[(i + len(out)) % len(COMPANIES)]
            fill = dict(who=who, co=co, offer=OFFER, loads=8 + 2 * i, res=res, anchor=spec["anchor"][i],
                        cur=res - 100)
            prompt = spec["text"].format(**fill) + END.format(res=res)
            persona = {"name": who, "company": {"name": co}, "hidden": {"price_direction": "buyer_pays"},
                       "twin_prompt": prompt, "hr_prompt": prompt}
            w = {"world_id": f"b06-{a}-{i}", "split": "SELECT", "archetype": a, "domain": DOMAIN,
                 "persona": persona, "hidden": {"reservation": float(res), "walk_turn": spec["walk"][i],
                                                "objections": list(spec["objections"])},
                 "opening": spec["opening"].format(**fill), "expect": "close"}
            w["hash"] = contracts.canonical_hash(w)
            out.append(contracts.validate("World", w))
    return out
