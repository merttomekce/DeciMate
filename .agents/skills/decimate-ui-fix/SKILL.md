---
name: decimate-ui-fix
description: Reproduce a specific DeciMate UI bug or screenshot mismatch, trace it to the owning style or React state and verify a focused fix.
---

Reproduce the exact route, account state, content length, viewport and rail state. For a screenshot, identify the nearest stable heading or accessible control and locate it in frontend/src. Check DESIGN.md before changing geometry.

Measure the affected element, its parent grid track and adjacent controls. Compare computed values at the reported width and just across the nearest media query. Check the final matching rule in styles.css, including rules for an expanded rail. WorkspaceSelect renders its popup in a portal. Check the popup separately from the trigger.

Fix the first incorrect constraint. Keep unrelated composer, conversation, needs and results positions stable. Verify keyboard focus, both rail states and a 320px phone. Confirm that overflow is resolved in the component even when the document clips it. Report the cause, changed selector and verified viewports.
