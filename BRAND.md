# Android Brake Shaker

**Short name:** ABS  
**Tagline:** Strap a phone. Feel the brakes.

A pun on anti-lock brakes — the first effect you notice when the phone starts buzzing.

## Voice

Direct and mechanical. Short sentences. No sim-racing slang wall. Say “for iRacing” when it helps; never claim an official partnership, and never use the iRacing logo or wordmark as branding.

## Palette

| Token | Hex | Use |
| --- | --- | --- |
| `brake` | `#E10600` | Primary CTA, live indicator, accent |
| `amber` | `#FFB000` | ABS warning / shift-light energy, secondary accent |
| `asphalt` | `#14171C` | Dark surfaces, hero background |
| `concrete` | `#EEF1F4` | Light page background, text on dark |
| `steel` | `#8B939E` | Muted labels and secondary text |

Avoid purple gradients, cream paper themes, and glow stacks.

## Typography

- **Display / brand:** [Barlow Condensed](https://fonts.google.com/specimen/Barlow+Condensed) (600–700). Tight, industrial, readable at logo scale.
- **Body:** [Barlow](https://fonts.google.com/specimen/Barlow) (400–500). Same family, easier paragraphs.
- Fallbacks: `"Barlow Condensed", "Arial Narrow", sans-serif` and `"Barlow", "Segoe UI", sans-serif`.

## Mark

The mark is a phone slab with three amber vibration ticks on each side and a brake-red pad at the bottom. Files:

- `brand/logo.svg` — full lockup (mark + wordmark)
- `brand/mark.svg` — mark only
- `brand/abs.ico` — Windows window / installer icon
- Android adaptive icons under `android/app/src/main/res/`

## Product strings

| Surface | String |
| --- | --- |
| Full name | Android Brake Shaker |
| Short | ABS |
| Android label | Android Brake Shaker |
| `applicationId` | `com.androidbrakeshaker.abs` |
| PC window | Android Brake Shaker |
| Config / logs | `%APPDATA%\AndroidBrakeShaker` (reads legacy `iRacingPhoneHaptics` once) |
| Website title | Android Brake Shaker — phone haptics for iRacing |

## Disclaimer (footer / About)

iRacing is a trademark of its owner. Android Brake Shaker is an independent project and is not affiliated with, endorsed by, or sponsored by iRacing.com Motorsport Simulations.
