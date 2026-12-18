# Public datasets for the photo model

Checked on 2026-12-17.

"Checked" means read from the host's own page or metadata API. "Reported" means
it came from a search result and has not been confirmed.

## Candidates

| Dataset | Helps with | Size | Licence | Classes / content |
|---|---|---|---|---|
| [RDD2022](https://figshare.com/articles/dataset/RDD2022_-_The_multi-national_Road_Damage_Dataset_released_through_CRDDC_2022/21431547) | road damage | 13.26 GB zip (checked). India-only zip listed as 502 MB, but its link returned 403 | CC BY-SA 4.0 (checked, [authors' README](https://github.com/sekilab/RoadDamageDetector)) | longitudinal crack, transverse crack, alligator crack, pothole |
| [RDD2022 mirror](https://huggingface.co/datasets/dronefreak/RDD2022) (unofficial) | road damage | India files only: probably about 0.5 GB (not measured) | CC BY-SA 4.0 (checked) | same 4; filenames start with the country |
| [Road Issues Detection](https://www.kaggle.com/datasets/programmerrdai/road-issues-detection-dataset) | road damage, garbage | 503 MB (checked) | Says MIT, but it is compiled from other people's sets, so **do not rely on it** | pothole, damaged road, broken sign, illegal parking, litter, mixed |
| [TACO](https://zenodo.org/records/3587843) | garbage | 2.72 GB (checked) | CC BY 4.0 (checked) | litter object types; mostly close-ups |
| [pLitterStreet](https://zenodo.org/records/8288500) | garbage | 13.7 GB (checked) | CC BY 4.0 (checked) | street litter from vehicle cameras and phones; Thailand, Cambodia, Sri Lanka and others |
| [Roadway Flooding](https://www.kaggle.com/datasets/saurabhshahane/roadway-flooding-image-dataset) ([original DOI](https://doi.org/10.17632/t395bwcvbw.1)) | waterlogging | 17 MB (checked) | CC BY 4.0 (checked) | flooded roads with water masks; 441 images according to the listing |
| [STURM-FloodDepth](https://zenodo.org/records/14833532) | waterlogging, maybe depth later | 176 MB (checked) | CC BY 4.0 (checked) | 3,367 vehicle crops in 5 levels relative to the vehicle |
| [Fallen Trees On Road](https://universe.roboflow.com/fallen-tree-on-roads/fallen-trees-on-road) and other Roboflow sets | fallen tree | about 234 to 3,400 images per set (reported) | CC BY 4.0 as stated by each uploader (reported) | fallen tree boxes. Needs a free Roboflow account |
| [Incidents1M](https://github.com/ethanweber/IncidentsDataset) | waterlogging, construction | image URL lists; size unknown | No licence stated | includes `flooded`, `under construction`, `blocked`, `dirty contamined`. **No fallen-tree class** (checked). Access by request form |

## Looked at and not recommended

| Dataset | Why not |
|---|---|
| [MOCS](https://datavlab.ai/post/construction-safety-datasets), [SODA](https://arxiv.org/abs/2202.09554) | Workers and machines inside building sites, not roadworks seen from a street. Licences reported as non-commercial or conflicting |
| [SpotGarbage GINI](https://github.com/spotgarbage/spotgarbage-GINI) | Web-crawled images, README states no licence |
| [MediaEval 2018 flood passability](http://multimediaeval.org/docs/MediaEval2018_UsageAgreement.pdf) | Has road-passability labels, but is non-commercial with a usage agreement, and no working download was found |

## Gaps: public data does not cover these

| Need | Situation |
|---|---|
| Water depth (ankle / knee / above knee) | No dataset found with these bands. STURM levels are relative to vehicles, so they must not be renamed into our bands. Needs our own labels |
| Passable by foot / motorbike / car / bus | No usable dataset. Needs our own labels |
| Construction | Weak. Mostly our own Kathmandu photos |
| Fallen tree | Small, unverified sets. May stay `assessed: false` at first |
| "none" (normal street) | Needs ordinary street photos, ideally our own |
| Kathmandu | No public Kathmandu set was identified. Our photos are the only real test of local performance |

## Two risks to handle in training

1. **The model can learn the dataset instead of the problem.** If every flood
   photo comes from one source, "that camera style" predicts "waterlogging".
   We reduce this by using several sources per class where possible and by
   testing on Kathmandu photos.
2. **A missing label is not a "no".** A road-damage photo from RDD2022 was never
   checked for garbage. Training must skip those unknown labels (a masked loss)
   instead of treating them as absent.

## What is actually used

| Source | Photos | Label taken from it |
|---|---|---|
| RDD2022 India, via the mirror | random 2,500 of 7,706 | road damage yes/no |
| STURM-FloodDepth, Levels 1-4 | 2,567 | waterlogging yes |
| Roadway Flooding | 441 | waterlogging yes |
| pLitterStreet, photos with an annotated pile | 349 | garbage yes |
| [Hand checks](labels/assistant_review.csv) on road and litter photos | 275 | waterlogging and garbage yes/no |

Road Issues was skipped because of its licence.

The hand checks were made by the AI assistant from small previews, not by a
person who was there. Check a sample before relying on them. There is no
trained data for construction or fallen tree.

## RDD2022 official download (2026-12-19)

| Item | Value |
|---|---|
| Source | Official figshare record, [doi:10.6084/m9.figshare.21431547.v1](https://doi.org/10.6084/m9.figshare.21431547.v1), file `RDD2022_released_through_CRDDC2022.zip` (13.26 GB, one zip per country inside) |
| What we took | Only `India.zip` (502 MiB), `Japan.zip` (1023 MiB), `Czech.zip` (245 MiB), read out of the big zip by range requests |
| Licence | **The figshare record states no licence** (its `license` field is empty). The dataset authors' [README](https://github.com/sekilab/RoadDamageDetector) states **CC BY-SA 4.0**. We use that, and note that the stated licence came from the authors' GitHub page, not from figshare |
| Labels | Pascal VOC XML for the training part only; the test part has no labels, so we cut our own validation split (see below) |
| Kept classes | D00 longitudinal crack, D10 transverse crack, D20 alligator crack, D40 pothole. Other label types (for example crosswalk and white-line blur in Japan) are dropped |
| Split | By blocks of 50 consecutive photo numbers, seeded, about 15% validation, so near-identical neighbouring frames never sit on both sides |
| Counts | India 6,312 train / 1,394 val; Japan 8,947 / 1,559; Czech 2,446 / 383 photos |
| Note | Many photos have no kept box (India 4,483 of 7,706). They are used as "nothing here" photos, but nobody confirmed they are free of damage |
| Training software | Ultralytics YOLO is AGPL-3.0 licensed. Weights trained with it may carry obligations for how the project is distributed: ask your supervisor or check before release |

## Licence notes

- CC BY needs credit. CC BY-SA also requires shared adaptations to use the same
  licence; whether that covers trained weights is not settled, so say so if asked.
- Keep the credit list in the project report.
- **Flood photo provenance:** several Roadway Flooding photos carry news-agency
  watermarks, and STURM crops come from another collection of web photos. The
  stated CC BY licence may not cover the underlying photos.
