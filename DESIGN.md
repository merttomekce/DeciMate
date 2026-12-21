# DeciMate design foundation

This document records shared design guidance for the landing page and the application. The workspace uses the visual settings below. Record decisions that also apply to the landing page here.

## Landing page

- Explain the product through the user workflow. Start with needs, show how evidence narrows options, and make candidate reasons visible.
- Use Hallmark to explore visual direction and page structure. Use the workspace palette and type.
- Use the TV example and clearly label example research. Ground product claims in the [scope](knowledge/scope.md) and in working behavior.

## Application

- In the empty Research composer, cycle through five buying requests with a typewriter effect. Hide the hint on focus and while the field has a value. Keep the field size fixed during typing and show a single static example for reduced motion.

- In product results, distinguish matches from products the user saved. Lead with the product, price and verified highlights. Show missing or conflicting information beside the result. Keep the checks, correction tools and source links under **Details & sources**.

- In **Your search**, show one value per line with plain labels. Collapse repeated budget and screen limits, preserve different targets, and distinguish must-haves from optional preferences. Keep raw fields available in the admin audit.

- Keep the first request and assistant questions in the left conversation pane after submission. Put editable requirements above interactive recommendations on the right. Keep the composer available for revisions, stack both panes on phones, and leave the opening composer layout in place. Use the decision map in the operator test and audit view.
- Give the shortlist a dedicated navigation destination. Removing a shortlist item keeps it in chat results. Hide and restore products in the results view. Show evidence and uncertainty beside each result and keep detailed sources in a disclosure.
- Keep Model settings in the shared workspace shell. Use centered, equally sized controls and compact labels in the collapsed rail. On narrow phones, use icons with accessible names for toolbar actions.
- In administration, keep overview metrics close to their definitions. Give accounts, research audits and activity their own sections with keyboard-reachable filters and row actions.
- Label shortlisted, pending, and eliminated candidates in text. Use color as a secondary cue and keep keyboard focus visible. Explain uncertainty in the candidate's own context.
- Put source URL, model code, and check time near the findings they support. Keep the decision history and undo action discoverable from the related decision.
- Preserve access to candidate reasons and sources on narrow screens. Check keyboard navigation and the mobile layout on the first prototype.

- Use themed option lists for compact selections and explicit action buttons for workflow navigation. Keep citations and inline references recognizable as links.

## Workspace theme

| Role | Token | Hex |
| --- | --- | --- |
| Background | `--canvas` | `#0D0D0E` |
| Fields | `--canvas-warm` | `#121213` |
| Reading surface | `--surface` | `#1A1919` |
| Rail | `--sidebar` | `#151515` |
| Primary bronze | `--brand` | `#DFA76F` |
| Bronze hover | `--brand-hover` | `#F6C693` |
| Mark and rail action | `--accent` | `#D49A61` |
| Selected surface | `--bronze-soft` | `#38291E` |
| Body and secondary text | `--text`, `--muted` | `#F6F2EC`, `#BCB5AD` |
| Keyboard focus | `--focus` | `#FFCE99` |

- Reserve bronze for actions, selection, provenance links and prices. Use dark ink on bronze fills. Research and Second Hand share the same rail, account controls and model settings. The mode switch stands alone in the header. Its indicator slides for 540 ms and the panels ease across in 680 ms. Research exits to the left when Second Hand enters from the right. Reverse this motion on return and keep the rail and its navigation icons in place. Animate the history list when its contents change. History expands the rail smoothly and reveals labels and records in sequence. Respect reduced motion. It pairs the photo and editor on desktop and places the photo first on phones. Use separators between offers and label seller claims in words.

- Keep the rail and mode switch stationary during page changes. Shortlist, comparison, listing details and selling move horizontally by navigation depth. Settings opens vertically and reverses on return. Let the departing text fade before the next heading becomes readable. During a search, only carry an example into the requirements summary if it matches the submitted request and category. The account menu opens from the avatar and closes on Escape, outside interaction or a second press. Reduced motion keeps focus and selection feedback without spatial animation.

- Use the black and bronze tokens in `frontend/src/styles.css` for the opening, workspace, Second Hand and administration. The desktop rail uses the DeciMate branching mark and compact research actions. The labeled History action and brand mark toggle the rail between icon and expanded views. The expanded view shows DeciMate and recent research. History fades in when the rail opens. The rail and phone history disclosure snap to the requested state with reduced motion. Account access sits at the lower left. The phone header drops the descriptor and then the wordmark as space runs out. The opening pairs the buying brief composer with a labeled example brief. Selecting a TV or laptop example fills the composer and traces how its budget and priorities become brief fields. The example is stationary when reduced motion is requested. Use translucent surfaces on the composer, stage controls, and compact phone header. Keep reading surfaces opaque and respect reduced transparency.
- Use the platform system sans with Helvetica Neue and system fallbacks. Maintain visible keyboard focus and keep the transcript, brief and product results in reading order from desktop to phone.
- Render the administrator decision graph on a dark graphite canvas. Emphasize the selected product’s connection, keep status text alongside color, and provide a labeled product picker for the same checks. Use 44 CSS pixel touch targets for key controls and 16 CSS pixel input text on phones.

See the [acceptance scenarios](knowledge/acceptance.md) for the checks on brief confirmation, evidence, decision history, and loading saved research.
