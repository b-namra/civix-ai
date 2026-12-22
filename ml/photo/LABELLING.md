# Labelling your Kathmandu photos

## Folders (under `D:\civix-photo-data\kathmandu`)

```
inbox\<place>\     copy phone photos here, one folder per place: inbox\Kalanki\
clean\             made by the script: no GPS or EXIF. Label and train on these
labels.csv         one row per clean photo
duplicates.csv     what the script skipped
```

```powershell
. .\ml\photo\env.ps1
python ml\photo\strip_and_dedupe.py
```

Then open `labels.csv` in Excel, save it as CSV, and keep `clean\` open beside it.

These photos are **test-only**. Training never sees them.

## Taking photos

- Shoot from where a traveller would stand, with the road surface visible.
- Include plenty of **normal dry, clean roads**, at least as many as any one problem.
- Vary place, weather and time of day. Ten places once beats one place ten times.
- Do not photograph people close up. Faces and number plates are not blurred
  automatically, so crop or avoid them, and do not share the photos.
- Never enter water or traffic to get a photo.

## The rule for every column

Write only what you can see in the photo. If you cannot tell, write `unsure`.
**Leave a cell empty only if you have not looked.** Empty and `unsure` are both
skipped in training and testing; they are never treated as "no".

## Problem columns: `yes`, `no`, `unsure`

| Column | `yes` when | Not enough on its own |
|---|---|---|
| waterlogging | Water standing or flowing on the road or footpath | Wet shine after rain, a river in its bed |
| road_damage | Pothole, broken or missing surface, wide or web-like cracks | Faded paint, a thin single crack, a patched repair |
| garbage | A pile or heap, or 5 or more pieces of litter close together | One or two stray items, a closed bin |
| construction | Roadworks or building materials taking road or footpath space: trench, gravel pile, barrier | A building site entirely behind a wall |
| fallen_tree (v1 name; from contract v2 both this and construction are labelled `obstruction`) | A fallen tree or large branch on or over the road or footpath | Standing or trimmed trees, small twigs |

`none` has no column. A photo is "none" when all five are `no`.

## water_depth: `none`, `ankle`, `knee`, `above_knee`, `unsure`

Judge the **deepest part of the travelled way**, against an adult.

| Value | Depth | Visual clue |
|---|---|---|
| none | no standing water | dry, or only a wet shine |
| ankle | up to about 15 cm | covers shoes; less than half a motorbike's or car's wheel hub height |
| knee | about 15 to 50 cm | up a shin; around a motorbike axle or a car's hub |
| above_knee | over about 50 cm | most of a car wheel under water |
| unsure | | nothing in the water to measure against |

## foot, motorbike, car, bus: `yes`, `no`, `unsure`

"Could this traveller get through this stretch **as it looks now**, without
unusual risk?" Judge each one separately. A blocked footpath with an open road
can be `car = yes`, `foot = unsure`. Moving water or water hiding the surface is
`unsure` at best. These are your judgement from a picture, not a safety rule.

## Check your own work

Relabel 30 random photos a week later without looking at the first answers.
Count the disagreements and report that number: it is the ceiling on how
accurate the model can be.

## STURM-FloodDepth levels (proposal, not yet used)

STURM grades water against a car and does not document its levels. This reading
comes from viewing sample images, so confirm it before depth training.

| STURM | What the samples show | Our water_depth |
|---|---|---|
| Level0 | Wheels essentially clear; ground dry, wet or unclear | unsure (cannot separate none from ankle) |
| Level1 | Water on the lower part of the tyre | unsure (spans ankle and knee) |
| Level2 | Water up to about the wheel arch or bumper | unsure (spans knee and above_knee) |
| Level3 | Bonnet under or nearly under water | above_knee |
| Level4 | Mostly only the roof showing | above_knee |

Only Level3 and Level4 give a depth label. STURM is **never** used for foot,
motorbike, car or bus labels.
