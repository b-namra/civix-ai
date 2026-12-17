# Public datasets for the photo model

Checked on 2026-12-17. **Nothing has been downloaded yet.**

"Checked" means read from the host's own page or metadata API. "Reported" means
it came from a search result and has not been confirmed.

## Candidates

| Dataset | Helps with | Size | Licence | Classes / content |
|---|---|---|---|---|
| [RDD2022](https://figshare.com/articles/dataset/RDD2022_-_The_multi-national_Road_Damage_Dataset_released_through_CRDDC_2022/21431547) | road damage | 13.26 GB zip (checked). India-only zip listed as 502 MB, but its link returned 403 | CC BY-SA 4.0 (checked, [authors' README](https://github.com/sekilab/RoadDamageDetector)) | longitudinal crack, transverse crack, alligator crack, pothole |
| [RDD2022 mirror](https://huggingface.co/datasets/dronefreak/RDD2022) (unofficial) | road damage | India files only: probably about 0.5 GB (not measured) | CC BY-SA 4.0 (checked) | same 4; filenames start with the country |
| [Road Issues Detection](https://www.kaggle.com/datasets/programmerrdai/road-issues-detection-dataset) | road damage, garbage | 503 MB (checked) | Says MIT, but it is compiled from other people's sets, so **do not rely on it** | pothole, damaged road, broken sign, illegal parking, litter, mixed |
| [TACO](https://zenodo.org/records/3587843) | garbage | 2.72 GB (checked) | CC BY 4.0 (checked) | litter object types; mostly close-ups |
| [pLitterStreet](https://zenodo.org/records/8288500) | garbage | 13.7 GB (checked) | CC BY 4.0 (checked) | street litter from vehicle cameras; Thailand, Vietnam, Sri Lanka (reported) |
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

## Proposed first download (each under 1 GB)

Roadway Flooding (17 MB), STURM-FloodDepth (176 MB), Road Issues (503 MB, for
experiments only because of the licence), and the India files of the RDD2022
mirror (about 0.5 GB). Together this is about 1.2 GB, so it needs approval.
TACO, pLitterStreet and the full RDD2022 zip are each over 1 GB.

## Licence notes

- CC BY needs credit. CC BY-SA also requires shared adaptations to use the same
  licence; whether that covers trained weights is not settled, so say so if asked.
- Keep the credit list in the project report.
