# Taking your own pothole and crack photos

Goal: photos that match what the model sees from Mapillary (a camera looking down the
road) and that can be split by area, so we measure it on streets it has never seen.
Photos stay on D: (`D:\civix-photo-data\phone\`). Never commit them.

## Why area matters
The Mapillary sample is split by area: the valley is cut into blocks of 2 x 2 cells
(cell = 0.009 degrees, grid origin 27.60 N, 85.20 E, same as `mapillary_sample.py`),
and about 20% of the blocks are validation. Two photos of the same pothole from a few
metres apart are nearly the same picture. If one goes to training and one to testing,
the score is fake. So the rule is: **every photo from one place goes to the same side.**

## What to photograph
- **Where:** prefer streets that are NOT in the Mapillary training blocks. Those make
  the cleanest held-out test. I will give you a list of free blocks once you tell me
  which part of the valley you can reach. Cover several different areas (at least 10
  blocks), not one street.
- **What:** real potholes, cracks (long, cross, alligator), and also plain good road,
  patched road, manholes, shadows and puddles. The model must learn what is NOT damage.
  Aim for about half of the photos to have no damage.
- **How many:** 300 to 500 photos total is useful. At most 5 photos per damage spot.
- **Conditions:** mix dry and wet, sun and shade, morning and evening. Include June to
  October if you can. Damage looks different when wet.

## How to shoot
- **Hold the phone in landscape, chest height, facing along the road** like a
  dashboard camera. Most training photos look like this, so these are the ones that
  measure what the system will really see.
- **Distance:** a pothole should fill about 3% to 20% of the picture. Roughly 2 to 6
  metres ahead of you. Do not stand over it, that is a different kind of picture.
- **Extra close-ups (optional):** a second photo from about 1 metre, labelled as a
  close-up. Keep these in a separate folder `closeup/`. They help show size, but they
  are not what we test on.
- Keep the road surface in at least a third of the frame. Do not zoom. Use the normal
  1x lens.
- No motion blur: stop walking or stand still when you press the button. Tap to focus
  on the road.
- Do not use filters, HDR beauty modes or a flash.
- Traffic: wait for a gap, and do not step into the road.

## File settings
- Take the highest normal resolution (JPEG, 12 MP or more). Do not use "HEIC" if you
  can pick JPEG. Training will shrink them to 1024 px on the long side, like Mapillary.
- Keep the originals untouched.

## GPS and EXIF
- **Turn location tagging ON** in the camera app. The GPS is how we put each photo in
  a block. Without it the photo cannot be used for a held-out test.
- Wait a few seconds outdoors before you start, so the location is accurate (about 10 m).
- Do not edit or re-save in an app that strips EXIF. Copy the files straight from the
  phone to D:.
- I will read the GPS and the time once, write them into a CSV (`phone_manifest.csv`
  with file, lat, lon, block, split, date), and then make a copy of each photo **with
  the GPS removed** for training and sharing. Originals with GPS never leave your laptop.
- If a photo has no GPS, write the street name in a note. I will place it by hand.

## Privacy
- Faces and number plates: avoid them. If they are in the frame, I will blur them
  before any photo is shown or shared.
- Do not photograph inside private property.

## Splitting rule I will apply
1. Work out the block for each photo from its GPS.
2. Blocks that already hold Mapillary training photos stay training. Blocks that hold
   Mapillary validation photos stay validation.
3. For new blocks, I choose validation or test at random with a fixed seed, about 40%
   of blocks. The choice is by block, never by photo.
4. Photos from the same block and the same day count as one group in every report.

## What you should NOT do
- Do not take the same pothole from many angles to "get more data".
- Do not pick only the worst roads. We would learn that every road is broken.
- Do not label anything yourself yet. Label Studio comes after the photos are sorted.

## Not verified
The Mapillary photos have no confirmed licence, but your own photos are yours, so
they are the safest data to publish. This is why they are worth the effort.
