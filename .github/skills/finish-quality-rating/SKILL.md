---
name: finish-quality-rating
description: Rate the interior finish quality (calidad de acabados) of property listings from their photos using the project rubric rubrics/finish_quality/v2.yaml, writing one rating.json per listing. Use when asked to rate, classify or score finish quality of listings in data/finish_quality/.
---

# Finish-quality rating

Rate each listing's finish quality from its photos, following
`rubrics/finish_quality/v2.yaml` exactly. That file is the source of truth: levels,
parts, weights, flags, decision rules, reliability score, review statuses and the
output contract. Read it fully before rating.

## Which listings to rate

The work queue is `data/finish_quality/c21/manifest.csv`, one row per listing. Rate
only rows where `download_status` is `done` and `rating_status` is not `rated`, and
whose folder has no `rating.json` yet. Take them in manifest order, unless the user
names a department (the `department` column) or a number of listings. Work in batches
of at most 50 listings per request, and stop after the batch.

Do not edit `manifest.csv`: a downloader may be writing it. Progress is recorded by
running, after each batch:

    uv run python pipelines/finish_quality/download_c21_photos.py status

which marks listings with a valid `rating.json` as rated and lists invalid ones.

## Input, per listing

The folder `data/finish_quality/c21/listings/<folder>/` (the manifest's `folder`
column) holds:

- `listing.json`: `listing_key`, property type, operation, location and the
  structured fields the rubric allows (condition, construction_quality, year_built,
  floor_type, kitchen, building_class, amenities). Prices are deliberately absent.
- `photo_1.jpg` ... `photo_10.jpg`: up to ten photos spread across the listing's
  gallery, listed in `listing.json` under `photos`. They are small (about 400 x 300
  pixels).

Ignore `plan.json`.

## Procedure, for every listing

1. Read `listing.json`.
2. Open and look at every photo listed in it. Base the rating only on what is
   visible in these photos. If you cannot open or see an image, do not guess: say so
   in `review_reasons` (`photo_not_viewable`) and treat that photo as unusable.
3. Rate each rubric part 1-5 from visible evidence; set a part to null when it is not
   visible. Never infer finishes from the façade, the neighbourhood or file names.
4. Compute `overall_level` with the rubric's weighted-average rule, and apply its
   flags and hard rules.
5. Score `reliability_score` with the rubric's five components, then set
   `review_status`, `review_priority` and `review_reasons` from its thresholds.
6. Compare with `structured_fields` only for the `data_agreement` component. Never
   use them to set levels.
7. Write `rating.json` in the listing's folder, valid against the rubric's
   `output_contract.json_schema`:
   - `listing_key` from `listing.json`;
   - `rubric_version`: `v2`;
   - `rater`: the exact model you are running as, e.g. `copilot/<model-name>`;
   - `photos_used`: the `source_url` of each photo you actually used;
   - `evidence`: a few words per rated part describing what you saw, e.g.
     `{"floors": "light porcelain tile, large format"}`.

## Rules

- Never use or look up prices. Do not open listing URLs or fetch anything online.
- Write only `rating.json` files inside listing folders; nothing else.
- One `rating.json` per listing; overwrite it only when asked to re-rate.
- When a batch is done, run the `status` command above and report how many listings
  were rated, and how many fall under each `review_status`.
