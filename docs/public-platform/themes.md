# Public website themes

## How a preference reaches the screen

The preference is `light`, `dark` or `system`. The effective scheme is always light or dark. The page uses the same SSR markup and routes for all three preferences.

1. Nuxt emits a small, synchronous head script from [shared/theme.ts](../../apps/web/shared/theme.ts) before the body. It reads the `sheriff-theme-v1` localStorage key, validates it and sets `data-preference` and `data-theme` on the document element. A missing, invalid or inaccessible value follows the OS. The script contains only build-time constants. No changes to CSP, cookies or request headers are required by the repository configuration. If a hosting layer uses script hashes or nonces, include this head script along with Nuxt's own inline scripts.
2. [theme.css](../../apps/web/app/assets/theme.css) supplies the light defaults and a screen-only dark override. Native form controls inherit the root color scheme through the body. Print uses the light palette and hides the switcher and WebGL maps. The existing guide print rules still apply. The theme icon is chosen with CSS before hydration.
3. [ThemeSwitcher.vue](../../apps/web/app/components/ThemeSwitcher.vue) mounts [useTheme](../../apps/web/app/composables/useTheme.ts) once in the application header or error page. The selected item is announced as a checked menu radio. Arrow keys, Home, End, Enter, Space and Escape work with the menu. Clicking outside or moving focus away dismisses it.
4. The composable updates the attributes, browser theme-color and reactive scheme. OS changes affect System only. User choices write a single key. Other tabs process storage changes, removal and clearing without writing back. If storage is blocked a choice remains local to that visit. Search URLs, favorites and checklist data have their own independent state.
5. CSS animates selected surfaces for 160 ms after mounting when motion is allowed. No route or component is keyed on the theme.

## Adding a component

- Use semantic properties from the table below. For example, use `background: var(--card)`, `color: var(--ink)` and `border: 1px solid var(--line)`. Use `--control-border` for an input boundary and `--focus` for a keyboard outline. Use `--on-brand` on a `--brand` background. Nuxt UI variables point to the shared palette, and the Tailwind dark variant uses the effective scheme.
- Add new roles to both palettes in one file. Keep structure, typography and spacing in the component or the existing shared sheet. Use `currentColor` for icons. Leave photographs, reference screenshots, official documents, advertisements and the original bridge mark unchanged.
- Use `<AuctionBadge :status="item.status" />` for a record. The existing `auctionStatus()` mapping in `shared/auction.ts` supplies the text, description and tone. Status buttons and applied filter chips use the same tone classes. Each tone derives background, text, outline, indicator, hover and selection properties from its indicator. Always keep the label visible.
- Prefer CSS for SVG series, HTML meters and guide charts. Include values, titles or a table. Pair gain and decline colors with signed numbers. Use `useScheme()` only for imperative renderers. Avoid remounting charts or fetching data on a palette change.
- Check text at 4.5:1 or higher, large text and essential graphics at 3:1 or higher, plus keyboard focus, reduced motion, forced colors and print. Check long content and the smallest phone width.

## MapLibre

The default basemap is a local style over municipal, road and river GeoJSON. [mapPaint.ts](../../apps/web/app/mapPaint.ts) reads concrete CSS colors because the WebGL renderer cannot resolve CSS variables. Keep the district list at five space-separated hex colors and the market list at six, starting with the missing-data color and continuing from low to high. Feature properties store a bin index. The same palette drives the legend and the fill expression.

Only paint properties are updated on existing layers, including an update when a map finishes loading after a switch. Thresholds, custom sources, camera, geographic filters, selected areas, periods, attribution and open property previews remain in place. The eight analytical measures share this mechanism. The external `NUXT_PUBLIC_MAP_STYLE` override retains its provider's base styling, attribution and license. Only application-owned overlays and controls are themed in that configuration.

The local data provides unnamed road lines, municipal names and boundaries, waterways and verified parcel centroids. Street and highway names, parks and parcel polygons would require additional licensed or public datasets. No new provider is required.

## Palette

| Role | Light | Dark |
| --- | --- | --- |
| Page | #FFFFFF | #0B1120 |
| Header | #FFFFFF | #0F172A |
| Primary surface | #FFFFFF | #111C2E |
| Secondary surface | #F3F6F8 | #101A2A |
| Property card | #FFFFFF | #162235 |
| Elevated surface, menu | #FFFFFF | #1E2D43 |
| Input | #FFFFFF | #101A2B |
| Primary text | #192F46 | #EDF3FB |
| Secondary text | #415367 | #CBD5E1 |
| Article text | #253F55 | #D6E0ED |
| Muted text | #526475 | #AEBED1 |
| Brand | #205BAA | #81B9FA |
| Link | #205BAA | #99CAFF |
| Hover | #EAF1F8 | #243449 |
| Selection | #E6EFFA | #213A59 |
| Divider | #DCE3E7 | #33465E |
| Control boundary | #718296 | #8095AF |
| Focus | #2168C3 | #8FC9FF |
| Success, advertised | #16683F | #75E3B2 |
| Warning, postponed | #825510 | #FFCA71 |
| Error, stayed | #A12D27 | #FF9D98 |
| Information, completed | #174F93 | #95C9FF |
| Chart series | #326AB0 | #86C2FF |
| Map land | #EDECE3 | #142031 |
| Water | #A4CDDC | #32658B |
| Property marker | #2863B0 | #85CCFF |
| Saved marker | #883667 | #F6AAD8 |
| Selected ring | #102B50 | #FFD37C |

## Verification

Use Node 24.15 or later within the 24.x line. In `apps/web` with dependencies installed, run the following commands. The browser suite serves a local synthetic publication and the production build on localhost. Set `PLAYWRIGHT_CHANNEL` to `msedge` to use an installed Edge browser.

```powershell
npm run typecheck
npm run build
npx playwright test
```

[Theme tests](../../apps/web/tests/theme.spec.ts) exercise early rendering with application scripts blocked, storage failures, OS and tab synchronization, search and map state, guides, charts, print, accessibility and seven viewport widths. Include manual checks of rendered map text and markers because DOM accessibility scanners cannot inspect WebGL pixels.
