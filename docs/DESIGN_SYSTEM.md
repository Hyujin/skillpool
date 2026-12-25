# SkillPool design system

**Authoritative visual reference for SkillPool.** All subsequent frontend work must follow the typography, spacing, theme, navigation, modal, status, responsive and accessibility conventions here. Reuse an existing shared component when it meets the need. Document any intentional departure, its justification and the affected screens alongside the change. Update this reference when a shared convention changes.

Use the existing React workspace components and CSS variables. Keep business data, permissions and navigation in the owning feature. A presentation change must not create an eligibility decision, approval state or new source of truth.

## Shared foundations

The following files are relative to `frontend/src/`. Start in `theme.css` for both light and dark values. Reference the semantic variable in component styles so a theme switch updates the whole workspace.

| Purpose | Contract |
|---|---|
| Brand and interaction | Keep the blue navigation, wordmark and orange selection accent. Use `--blue-solid`, `--on-solid`, `--blue-hover` and `--blue-link` for primary work and navigation. Use `--navigation-text` on the sidebar. |
| Surfaces | Place content on `--canvas`. Use `--surface` for panels, `--surface-subtle` for quiet regions, `--border` for separators and `--border-control` for inputs. Avoid stacking cards with shadows. Reserve `--card-shadow` for elevation that clarifies layering. |
| Text | Use `--font-interface` with `--text`, `--text-secondary` and `--text-muted`. Body, field label and metadata use `--type-body`, `--type-label` and `--type-meta` (15, 14 and 13 px at the default root). |
| Hierarchy | Use `--type-page` (22–28 px) for the primary heading and `--type-section` (18 px) for sections. Use `--weight-title` and `--weight-label` for emphasis. Title line height is 1.25, body line height is 1.5. Keep heading levels meaningful to screen readers. |
| Rhythm | `--space-1` through `--space-6` give 4, 8, 12, 16, 20 and 24 px. Use `--page-padding`, `--panel-padding` and the shell gutter before adding local margins. Group related facts using small gaps and separators. |
| Controls | Use `--radius-control`, `--radius-panel`, `--control-height` (40 px, 44 px on small screens), `--focus-ring` and `--focus-gap`. Sidebar focus uses `--navigation-focus`. Preserve native keyboard interaction. |

## Layout and interaction inventory

- `components/WorkspaceShell.tsx` and its stylesheet own navigation, the signed-in identity, current workspace, theme selector and top bar. Use the existing groups and item permissions. Preserve the collapsed sidebar and mobile drawer. Place the workspace main region in the shared content column.
- `--width-workspace` caps operational layouts at 90 rem, `--width-form` limits focused forms to 44 rem and `--width-dialog` limits transactions to 38 rem. Allow grids to shrink with `minmax(0, 1fr)`. Keep wide data tables locally scrollable when stacking would obscure relationships. The account directory stacks each account on small screens with its role and actions together.
- CSS media queries use literal thresholds because CSS custom properties cannot directly set media conditions. Shared breakpoints are 980 px for permanent navigation and 640 px for small controls and stacked accounts. HR uses 1150 px for milestone columns and 760 px for queue and summary reflow. Test both sides of a changed threshold.
- Use router links for destinations and buttons for operations. Keep links recognizable after visiting. Use one blue primary action, outlined secondary controls and contextual text links. Mark destructive decisions with `data-destructive` inside `DialogActions`. Keep explicit approval and discard confirmations. Never make color the only indication of state.
- `components/ActionDialog.tsx` provides `ActionDialog`, `DialogTrigger`, `DialogActions` and record context. Keep the action title, internal scrolling, visible footer, busy guards, focus restoration and draft protection. Browsing, history and multi-step import remain workspace sections.
- `components/Status.tsx` combines readable text, a decorative SVG and a theme-aware tint. Use a known backend code or a tone justified by the displayed state. Success covers verified or completed work including separation. Attention covers pending and blocked work. Information covers scheduling. Danger covers rejection or failure. Unknown and inactive values stay neutral. Names, classifications and identifiers normally use plain text.
- `features/hr/ReportingCorrections.tsx` supplies the permission-gated header link and latest decision and outstanding counts. Keep zero counts quiet and the destination available. Do not add evidence, reasons or private record details to global notifications.
- `features/hr/employmentPresentation.ts` provides readable business labels and date-only formatting. Use UTC for calendar dates to prevent a one-day shift. Keep exact values for inputs, audit evidence, technical records and API payloads.

## Operational layouts

Lead with the page purpose or employee name. Keep the position, organization, identifiers and account linkage grouped beneath the name. Preserve tab order and deep links. Show employment, account activation and application access separately. Group checklist items by responsibility without implying sequence or adding a completion percentage.

Show actionable reviews first. State which records a preview represents. Use the server's scope and reviewer filters. A page of results cannot establish a company total. Distinguish an incomplete page, a loading request, a failed request and a confirmed empty result. Keep retry local to the affected section and preserve filters and unrelated work.

## Verification checklist

Inspect all affected roles in both themes at desktop and mobile widths. Check link and keyboard focus visibility, modal dismissal, long names, wrapping, table actions, disabled controls and empty or failed requests. Measure rendered contrast against the actual surface. Exercise existing deep links and permission boundaries. Record which browser states use live data and which use fixtures. Run the frontend regression, TypeScript build and whitespace checks before acceptance.
