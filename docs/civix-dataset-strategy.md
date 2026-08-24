# Nepal dataset and active-learning strategy

The Civix dataset is Nepal-specific. Foreign road-damage, litter, flood, and
road-scene datasets may support licensed transfer learning, but are not treated
as evidence of Nepal-domain performance.

```mermaid
flowchart LR
  Field[Nepal field collection] --> Private[raw / private]
  Transfer[Licensed transfer data] --> Private
  Private --> Redact[Privacy processing]
  Redact --> Annotate[Versioned annotation]
  Annotate --> GroupSplit[Geographic/video-group split]
  GroupSplit --> DVC[DVC dataset version]
  DVC --> Train[Training candidate]
  Production[Uncertain production samples] --> Review[Reviewer queue]
  Review -->|verified only| Annotate
```

The repository contains `raw`, `interim`, `processed`, `annotations`, `splits`,
and `metadata` directories; payloads are ignored by Git and intended for DVC.
The manifest records source, license, geography, capture date, category,
annotation version, privacy state, split, group ID, and SHA-256. Validation
rejects group leakage across train/validation/test.

Field collection must obtain lawful consent/authority, minimize faces and
license plates, record capture route/video groups, preserve original hashes,
separate annotators from test-set access, and document device, weather,
lighting, road type, municipality, and ward. Unverified citizen submissions
may enter an uncertainty queue but never automatic training.

Target classes are pothole, road damage, sinkhole where feasible, illegal
dumping, waterlogging, flood, road obstruction, fallen tree, landslide,
construction disruption, damaged infrastructure, and utility disruption.

