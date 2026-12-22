# Duplicate-report text pairs (SYNTHETIC)

`pairs_synthetic.jsonl` is a small hand-made set of report-text pairs, written for
this project to check the text-similarity matcher (`app/duplicates/text_matcher.py`).
**Every pair is synthetic:** invented sentences about real Kathmandu place names, not
reports anyone sent. No personal data.

Each line: `id`, `a`, `b`, `same` (true if both describe the same problem at the same
place), `note` (what makes the pair easy or hard), `synthetic: true`.

It has 60 pairs: 35 the same problem (English paraphrases, Nepali paraphrases, and
Nepali against English) and 25 different (the same wording at another place, the same
place with another problem, neighbouring place names, unrelated). Two-thirds of the
negatives are deliberately hard. One pair is too short to compare; the matcher gives
no score for it, and it is counted as "no score".

It tests the **text signal only**. In the app, distance, time, category and road
are separate signals, so "same wording, different place" pairs are usually kept
apart by distance anyway; here they show whether the text alone can tell places apart.

Run the evaluation (needs the model; downloads it on first run):

```
pip install sentence-transformers
python scripts/eval_duplicate_matcher.py                      # the configured model
python scripts/eval_duplicate_matcher.py --encoder baseline   # character 3-grams, no model
```

60 pairs is far too few for a reliable number: treat the result as a smoke test, and
replace it with real, labelled pairs from staff merge decisions when there are enough.
