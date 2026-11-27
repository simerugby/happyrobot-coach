import os

# fix4: the composer reads team8-live rounds/hints.json by default; tests never read the live team file
os.environ["COACH_HINTS"] = os.path.join(os.path.dirname(os.path.abspath(__file__)), "no-hints.json")
