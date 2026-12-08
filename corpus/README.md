# Corpus

The corpus is the fixed evidence base for the project. It holds one official statute and
three real privacy policies, each with canonical text, structural indices, and provenance
metadata.

Nothing in this directory is invented. Every file is either an official Government of India
publication or a policy published by the company concerned, captured on the date recorded in
its metadata.

## Contents

| Slug | Kind | Source | Words |
|---|---|---|---|
| `dpdp-act-2023` | legal | Digital Personal Data Protection Act, 2023, Gazette of India (No. 22 of 2023) | ~10,100 |
| `google-privacy` | policy | Google Privacy Policy, India locale | ~9,200 |
| `zomato-privacy` | policy | Eternal (formerly Zomato) Privacy Policy | ~7,000 |
| `tiktok-privacy` | policy | TikTok Privacy Policy, rest of world | ~8,700 |

Provenance for the TikTok selection is stored separately:

| File | Purpose |
|---|---|
| `sources/pib-1635206-59-apps-blocked.md` | Press Information Bureau release of 29 June 2020 listing 59 blocked applications, TikTok first |

## Why these three policies

The set gives the comparison task three distinct positions relative to Indian law:

- **Google** — international platform operating in India under one global policy with jurisdiction-specific supplements and a dedicated Key Terms glossary.
- **Eternal (Zomato)** — Indian-origin consumer platform handling identity, contact, location, payment, and delivery-partner data under Indian law.
- **TikTok** — item 1 of 59 applications blocked by MeitY on 29 June 2020 under section 69A of the Information Technology Act, 2000; retained as a rest-of-world comparison case.

Two caveats travel automatically with TikTok (`metadata.json` `scope_note` is forwarded into `DocumentMetadata.warnings` by `app/corpus.py`):

1. The captured TikTok policy is the rest-of-world version, not an India version, because the service is blocked in India. Scope differences are not evidence of unlawful conduct.
2. Blocking under section 69A IT Act is a security and sovereignty order, not a DPDP Act determination.

## Layout

```text
corpus/
  manifest.json                       index of every source
  README.md
  sources/
    pib-1635206-59-apps-blocked.md
  legal/
    dpdp-act-2023/
      raw/dpdp-act-2023.pdf           official Gazette of India PDF (source of truth)
      text/content.md                 geometry-clean canonical text
      structure/index.json            chapter > section index (all 44 official titles resolved)
      structure/statute_tree.json     full Stage 4 statutory AST (366 nodes, 62 mappable leaves,
                                      28 Sec 2 definitions, 196 cross-refs, Sec 40 rules links,
                                      structured 7-row Schedule penalties)
      metadata.json
  policies/
    <slug>/
      text/privacy-policy.md          raw captured markdown
      text/content.md                 canonical text (\n\n block-separated)
      structure/index.json            heading offsets
      metadata.json
```

## DPDP Act, 2023 Extraction (Stage 4)

`dpdp-act-2023` is extracted **directly from `raw/dpdp-act-2023.pdf`** by `app/statute.py` using
PyMuPDF line-coordinate geometry (`body x ∈ [114, 482]`, left/right margins separated, headers and
publication footers stripped):

- All **44 official Gazette section titles** are recovered automatically from left/right marginal notes (`title_status: "resolved"`).
- Cross-page broken sentences (`8(7)(a)`, `11(2)`, `33(1)`) are stitched cleanly with zero marginal-note corruption.
- Page 21's 3-column **Schedule** table is parsed into 7 structured `SchedulePenalty` entries linked directly onto Chapters II–IV obligation nodes.
- Every single one of the **366 AST nodes** satisfies `content.md[start:end] == quote`.

## Rebuilding

```bash
uv run python scripts/build_corpus.py
```

Rebuilding is 100% deterministic and offline (no network requests). Do not edit `content.md`, `index.json`, or `statute_tree.json` by hand.

## Remaining corpus gaps

- Notified DPDP Rules under Section 40 are not yet added (every leaf depending on rules is explicitly flagged with `depends_on_rules: true` and its governing `Section 40(2)` clause IDs so notified rules attach cleanly later).
- No standalone Terms of Service / EULA or Indian-language policy is included yet.
- Policy versions are captured at a single snapshot without version history.
