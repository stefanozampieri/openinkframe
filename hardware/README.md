# Hardware

CAD for the frame's printed parts. See the exploded view in the main README.

## Printable parts (`cadai/imported/`)

| File | Qty | What it is |
|---|---|---|
| `CornerKey.step`, `KeyTL.step`, `KeyTR.step`, `KeyBR.step` | 1 each | Corner keys that locate the panel between mat and backboard |
| `CaseBase.step` | 1 | Case base, fixed to the back of the backboard |
| `CaseLid.step` | 1 | Case lid |
| `Plungers.step` | 1 | The three button plungers |
| `Slider.step` | 1 | Power-switch slider |
| `AntennaPlate.step` | 1 | Plate over the board that carries the Wi-Fi antenna |

## Bought parts

- Picture frame, 30 × 40 cm, with glass, mat and backboard. The reference
  build uses this [Debex clip-on frame](https://www.galaxus.ch/fr/s14/product/debex-cadre-photo-a-clipser-30-x-40-cm-cadre-photo-8364441);
  the corner keys are sized for its 300 × 400 mm inside. The mat window
  and the backboard slot for the flex cable are cut by hand; their sizes are
  in `cadai/Mat.cadai.json` and `cadai/Backboard.cadai.json`.
- Seeed 13.3" E Ink Spectra 6 panel (T133A01), 208.8 × 284.7 mm, and the
  XIAO ePaper Display Board EE02 with a XIAO ESP32-S3 Plus. Both come in the
  [XIAO ePaper DIY Kit EE02 for 13.3" Spectra 6](https://www.seeedstudio.com/XIAO-ePaper-DIY-Kit-EE02-for-13-3-Spectratm-6-E-Ink.html).

## CAD sources (`cadai/`)

Parametric sources for CADAI, with the full assembly in
`EpaperFrame.cadaiasm.json`. Two referenced files are not included because
they are Seeed's own material: `imported/XIAO-ESP32S3.step` (Seeed's model of
the XIAO, download it from Seeed) and `textures/ee02_top.png`. The assembly
opens without them, minus the XIAO model and the board texture.

## Status

Work in progress. The frame and corner keys were last revised on
17 December 2026, the case on 15 December 2026. Check the fit on your own
frame before printing a batch.
