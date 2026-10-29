# Profit Centres logo exploration

Source skill: https://github.com/kaankiziltug/logo-design-skill/tree/main/skills/logo-design

## Brief

Profit Centres brings accountable ownership, approval decisions, cost-to-revenue links and exception review into GEIDI's finance workflow. The audience is Finance, cost owners and reviewers. The mark will primarily appear in the application header and as a compact product identifier.

Assumed character: precise, accountable, calm, approachable. Preserve the Profit Centres spelling, GEIDI relationship, and established navy `#16324A`, blue `#3477B0`, orange `#FAA95B` palette. Concepts start in one colour so the shape can be judged independently of the palette.

The current logo's recognizable assets are its product name, palette and GEIDI endorsement. Its stacked uppercase text and detailed currency symbol have limited legibility in a small app header. These concepts explore simpler standalone symbols with a readable name alongside.

Category references were studied using the installed skill's finance-banking and payments-fintech library, including Pagekit, Patreon, Square and npm for construction and comparison. Their artwork is reference material only and is not included in the deliverables. Avoid coins, currency signs, upward arrows, shields and gradient effects. Retaining blue is an explicit brand constraint.

Word map: centres / ownership / allocation / evidence / matching -> anchor / boundary / marked place / split / pairing / shared edge. Prefer a compact symbol plus wordmark because the full product name is long.

Success: readable silhouette at 16-32px, true one-colour and reversed rendering, simple filled SVG geometry, an obvious relationship to the product without drawing an accounting chart. Three concepts will be shown before the final logo kit or app replacement.

## Concept longlist

Scores are design judgments out of five for clarity, distinction, simplicity, relevance and small-size strength; they are not user research.

| Idea | Type | Clarity | Distinction | Simplicity | Relevance | Small size |
| --- | --- | --- | --- | --- | --- | --- |
| Centrepoint: an open C frames a deliberately marked centre | Letterform + abstract element | 5 | 4 | 5 | 5 | 5 |
| Assigned P: a P's counter holds a separate allocated unit | Letterform | 5 | 4 | 4 | 5 | 4 |
| Matched Entries: opposing brackets align around one shared space | Abstract combination | 4 | 4 | 5 | 5 | 5 |
| Register spine: a P built from a book spine | Letterform / pictorial | 4 | 3 | 4 | 4 | 4 |
| Evidence seam: two fields meet at a visibly retained join | Abstract | 3 | 3 | 5 | 4 | 5 |
| Nested PC: shared P and C counter | Monogram | 3 | 4 | 3 | 5 | 3 |
| Routed entry: a path enters one specific cell | Abstract | 4 | 3 | 3 | 4 | 3 |
| Aperture C: a circular C with a square opening | Letterform | 4 | 2 | 5 | 3 | 5 |
| Balance point: two equal masses rest on a centre | Abstract | 4 | 2 | 4 | 3 | 4 |
| Index tab: a distinctive fold in an accounting entry | Pictorial | 4 | 3 | 4 | 4 | 4 |

Build the first three: distinct silhouettes and two different mark types.

## Construction

- A, Centrepoint: the first square C could be read as an E. The second iteration uses circular radii 96/56, a 90-degree opening and a detached central square to separate the silhouettes more clearly.
- B, Assigned P: 256-unit canvas; 48-unit stem, 48-unit bowl corners and a generous rectangular counter; one detached square denotes an explicitly allocated unit. This retains the product initial, but the small inner unit needs careful 16px inspection.
- C, Matched Entries: opposing 48-unit brackets with consistent 32-unit outer corners, framing one shared negative space. The diagonal openings keep the two entries distinct in one colour. It is less literal than the letterforms and may initially read as an interface frame.

Wordmarks use custom drawn uppercase paths with consistent stems and open counters. No installed font is required to display the concept lockups. GEIDI is a parent-name endorsement, not a redesign of the corporate GEIDI mark.

## Checkpoint

The initial workflow called for a concept checkpoint. During development the user explicitly asked to put the new logo in the upper-left application header. That instruction authorizes application of a suitable direction now. Assigned P was selected for its recognizable product initial and its separate allocation square; the other drawings remain exploration files, not alternative application logos. A full identity kit was not requested.

The first applied version used the Assigned P exploration. The user's later reference replaces this with the supplied dollar-and-opposing-arrows symbol and explicitly requires Nunito for GEIDI, PROFIT and CENTRES. Current asset: `prototype/assets/profit-centres-logo.svg`; dark-background version: `prototype/assets/profit-centres-logo-dark.svg`; symbol: `prototype/assets/profit-centres-symbol.svg`. Lettering is actual Nunito ExtraBold (weight 800), converted to SVG outlines from the official Google Fonts variable font. The SIL OFL licence is in `prototype/assets/fonts/OFL.txt`. These files have no runtime font dependency.

The requested GEIDI blue is `#4591CE`, verified from the public `geidi.com/brand/geidi-logo-v2.svg` asset. The dark version uses the same brand's light blue `#7FB9E6`. Following the user's final wording direction, CENTRES is orange: `#F89939` on light backgrounds and `#FBB068` on dark backgrounds, both present in GEIDI's public brand asset. GEIDI and PROFIT stay blue. The old P drawings remain exploration history and are no longer used by the application.

The latest typography trial uses **Russo One Regular, weight 400**, as explicitly requested for a heavier, more masculine wordmark. Active files are `prototype/assets/profit-centres-logo-russo.svg` and `prototype/assets/profit-centres-logo-russo-dark.svg`. All three wording lines use the actual font converted to outlines. The Nunito variants remain available for comparison, and the application interface continues using Nunito. The Russo One licence and copyright notice are in `prototype/assets/fonts/RussoOne-OFL.txt`.

For the active light-mode Russo One lockup, GEIDI and PROFIT use the sidebar navy `#16324a`, per the user's latest correction. The symbol retains GEIDI blue `#4591CE`, CENTRES remains orange, and the dark-mode version keeps its light-blue lettering.

Trademark clearance has not been performed. Library comparison and geometry checks are design checks, not legal clearance.

## Validation

The P explorations received two rounds of SVG audits and browser-rendered test sheets. The replacement dollar/arrow symbol and both Nunito lockups were subsequently inspected in the application at desktop and mobile sizes. The symbol has 25 anchors. The full lockup has 479 anchors, predominantly from the actual Nunito glyph outlines. The audit flags that lettering complexity and the reference symbol's non-grid angles; these are retained to honor the requested font and supplied artwork. The files contain no gradients, embedded images, live text or runtime font dependency.

Use the blue lockup on the light header and the light-blue lockup on the dark header. The symbol also appears as a low-opacity expense-card watermark. Print specifications and trademark clearance are outside this application asset handoff.
