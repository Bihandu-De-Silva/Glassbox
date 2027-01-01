# Accessibility

The checklist is in section 13.4 of the [specification](PROJECT_SPEC.md#134-accessibility-checklist). This file records what the applicant page does not meet, or what nobody has checked yet.

## Known gaps

All of them come from Streamlit, which gives no control over these parts.

| Gap | Effect | What the page does instead |
|---|---|---|
| Hints and errors below a field are not linked to it in the code | A screen reader does not read them together with the field | The message above the button names every field to look at again |
| The focus does not move to a new message | Somebody who does not see the page may miss it | The message stands directly above or below the button |
| Streamlit's own texts, such as "Copy to clipboard", are in English | They are read out in English on the German page | Its hints inside the fields are hidden |

## Checked in Chromium

- The page language is set to `en` or `de`
- Every input has a label, and the headings are in order
- Text of hints, warnings and errors has a contrast of at least 4.5:1
- Nothing is cut off sideways at a width of 360 px, on the decision with reasons and alternatives too
- Every outcome is said in words. The colour of its box adds nothing

## Not checked yet

- Use with a screen reader
- Use with the keyboard alone, from start to end
- 200% zoom
