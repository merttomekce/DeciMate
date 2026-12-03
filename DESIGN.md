# DeciMate design foundation

This document records shared design guidance for the landing page and the application. The workspace uses the visual settings below. Record decisions that also apply to the landing page here.

## Landing page

- Explain the product through the user workflow. Start with needs, show how evidence narrows options, and make candidate reasons visible.
- Use Hallmark to explore visual direction and page structure. Use the shared palette and type once the team approves them.
- Use the TV example and clearly label example research. Ground product claims in the [scope](knowledge/scope.md) and in working behavior.

## Application

- Start with a single research conversation, a compact brief review, and a product list. Use the decision map in the operator view. Use Impeccable's Operate mode to prioritize clear interactions and legible comparisons.
- Show must-haves and preferences before the user confirms the brief. Show the product's recommendation state and reason together. Keep product evidence available behind a disclosure.
- Label shortlisted, pending, and eliminated candidates in text. Use color as a secondary cue and keep keyboard focus visible. Explain uncertainty in the candidate's own context.
- Put source URL, model code, and check time near the findings they support. Keep the decision history and undo action discoverable from the related decision.
- Preserve access to candidate reasons and sources on narrow screens. Check keyboard navigation and the mobile layout on the first prototype.

## Workspace theme

- Use warm off-white working surfaces, a graphite-green research library, and mint emphasis for selected controls and primary actions. The desktop rail uses the DeciMate branching mark and compact research actions. The labeled History action and brand mark toggle the rail between icon and expanded views. The expanded view shows DeciMate and recent research. History fades in after the rail starts widening. The rail and phone history disclosure snap to the requested state with reduced motion. Account access sits at the lower left. The phone header retains the “Decision studio” descriptor. The opening pairs the buying brief composer with a labeled example brief. Selecting a TV or laptop example fills the composer and traces how its budget and priorities become brief fields. The example is stationary when reduced motion is requested. Use translucent surfaces on the composer, stage controls, and compact phone header. Keep reading surfaces opaque and respect reduced transparency.
- Use the platform system sans with Helvetica Neue and system fallbacks. Group research stages in a segmented toolbar, with visible keyboard focus and a compact light header, a saved-research disclosure, and a sticky icon-and-text stage bar on phones.
- Render the actual decision graph on a light mint canvas. Emphasize the selected product’s connection and keep status text alongside color, show evidence next to the product list and map on wider displays, and bring the selected product into view when tapped on phones. Use 44 CSS pixel touch targets for key controls and 16 CSS pixel input text on phones.

See the [acceptance scenarios](knowledge/acceptance.md) for the checks on brief confirmation, evidence, decision history, and loading saved research.
