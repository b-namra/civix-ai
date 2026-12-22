# Viva notes: likely questions, short honest answers

Answers are meant to be said in a sentence or two. Where a number is quoted, its
source is [evaluation.md](evaluation.md); the design is in
[architecture.md](architecture.md).

## The project

**What problem does Civix AI solve?**
Citizens in the Kathmandu Valley report road and civic problems, and municipalities
see them in one place, deduplicated, routed to the responsible ward or municipal
office, and tracked to a fix with an after-photo. Travellers get routes that avoid
officially closed roads and slow down for roads people report as blocked.

**Who is it for?**
Citizens (report, follow areas and trips, get alerts), ward and municipal staff
(review, assign, resolve), and the public (map, Open311 and CAP feeds).

**What is actually new here, compared with an ordinary complaint app?**
Three things: road reports feed routing through explicit trust rules; duplicate
reports are merged by rules a person can undo; and every AI output is one capped
signal, never the decision.

**Why is AI only a small part?**
Because the data to justify more doesn't exist yet. With 34 located flood records and no
person-labelled Kathmandu photos, letting a model decide would be guessing. The
system is built so a better model can replace a weak one without changing the rules.

## Trust and safety

**Can one person close a road?**
No. Only officials close roads. Citizens can make a road "likely blocked", and that
needs at least two independent signed-in people; it slows routes 4x but never removes
the road.

**What stops someone creating many accounts?**
Reports count once per network address and once per device per road stretch, accounts
are rate-limited, and anonymous reports don't count toward blocking.

**Can the photo model close a road or raise a false alarm?**
It can add a capped amount of caution to a road a report is linked to. A photo alone
never makes a road "likely blocked".

**What happens if Redis or the rain feed goes down?**
Sign-in and reporting fail closed (they refuse rather than skip the limits). Without
fresh rain data, the risk table has no effect and no rain alerts are sent.

**How do you protect reporters' privacy?**
Public views never show who reported; photos go to object storage through signed links
bound to the declared size and type, are checked after upload, and only processed
copies can be public. Addresses and devices are stored as keyed hashes. Private flood
records are in a separate private repository.

## The models

**How good is the road-damage detector?**
On the public RDD India validation split: average F1 0.30 at a 0.25 cut-off and mAP50
0.32. It is cautious (precision 0.72, recall 0.24) and better at potholes and alligator
cracks than thin cracks.

**Has it been tested on Kathmandu roads?**
Not with person-checked labels yet. The Kathmandu labels we have were drawn by an AI
and not audited, so I don't quote them as accuracy. A phone-photo test labelled by a
person is the next step.

**Is "flood-prone" a flood prediction?**
No. It is a percentile ranking of how much a road's terrain resembles places where
problems were reported. It is not a probability, a low value doesn't mean safe, and it
only adds caution while it is raining.

**Does the flood model work at all?**
Modestly. With the place held out and compared only with the valley floor, 12 of 34
reported zones land in the top 10% of roads, against 3 or 4 expected by chance
(interval 22 to 52%). Gradient boosting failed that test, so it isn't used for the
ranking.

**What is its false-alarm rate?**
It can't be measured: there are no records of a road staying dry. I don't quote one.

**Why did adding rain not improve the flood model?**
Rain is the same for every road on a given day, so it can't say *which* road; and 13
events are too few to learn how much rain matters.

**Where do 30 mm in 3 h and 50 mm in 24 h come from?**
From how often a report existed on days with that much rain at the Babarmahal gauge:
the rate jumps past those levels. It describes reporting, not flooding.

**How does duplicate detection work?**
Rules: same category, close in space and time, plus a matching road or photo for small
point problems like potholes. Unsure cases go to staff; any automatic merge can be
split again.

**What does the text matcher add, and can it merge on its own?**
It compares report descriptions in Nepali and English with a pretrained multilingual
sentence model, as one extra signal. It's capped below the level that counts as
corroborating evidence, so it can never merge on its own. Its threshold still has to be
set by running the evaluation script with the model.

**Why not train your own Nepali language model?**
There's no labelled data to train it on. A pretrained multilingual model that covers
Nepali is the honest starting point, measured on a small synthetic pair set until real
staff decisions exist.

## Engineering

**How does routing work?**
A* over the OpenStreetMap road network of the valley, with road conditions asked for
at the time the traveller reaches each road, so a closure later in the day doesn't
block a trip now. Open trips are re-checked when a road changes.

**Are travel times accurate?**
They are estimates from road class and OSM speed limits, not measured Kathmandu
traffic. Good enough to compare routes, not to promise arrival times.

**How do you know the system handles load?**
There is a Locust load test for routing, the map, reports and alert streams
([load-test.md](load-test.md)); I ran it only as a smoke test here, and the capacity
numbers come from a run on a staging server.

**How did you test it?**
Focused unit and integration tests per feature against a real PostgreSQL/PostGIS and
Redis, a replay of the September 2024 floods, and type and lint checks. Model numbers
come from held-out splits described in each report.

**How are alerts kept from becoming spam?**
The same news reaches a person once in 2 hours, at most 6 alerts an hour are sent (the
rest are listed), and a planned trip gets one alert per departure and status.

**What is the CAP feed?**
A standard (OASIS CAP 1.2) feed of official alerts only, so other systems can reuse
them; it never includes citizen verdicts, photo AI or rain heuristics.

## Data and ethics

**Where does your data come from, and can you publish it?**
OpenStreetMap (ODbL), Copernicus DEM, NASA rain products, Open-Meteo, public RDD2022
photos, and published news reports for the replay. Records whose terms are unclear stay
in the private repository; the replay quotes no text and cites each source.

**Did you invent any data?**
The replay's citizen reports and the duplicate text pairs are synthetic and labelled as
such. Official closures are never invented; where no source placed a report exactly,
the placement is marked "inferred".

**What are the biggest weaknesses?**
Few labels (34 located flood records, no person-checked Kathmandu photos), rule weights
that are first guesses, and estimated travel speeds.

**What would you do next with more time?**
Collect person-labelled Kathmandu photos, gather "passable" reports as negatives for
the flood ranking, use staff merge decisions to measure duplicates, and calibrate the
rule weights against them.
