# Visual Asset Consistency QA

## Lock the identity reference

- Fix one approved reference image as the identity source before generating variants. Treat the face, hairstyle and overall character design in that reference as locked unless the user asks to change them.

- Change only the element the user named, such as the outfit, pose, scene or accessory. Regenerate rather than present a variant where the person became someone else.

- When applying a character to a supplied video or image, replace the face, hairstyle and clothing with the character's own. Confirm that scope with the user's wording before generating when any of the three is ambiguous.

- Keep proportions plausible for the character and scene. Check limbs, head size and posture in every generated variant, not only in the first one.

- Compare each variant against the current version before asking for approval. Name the visible difference in plain terms, and remake it when the requested change is too subtle to see.

## Apply the stated standard to every item

- Write down the standard the user stated, such as one background, one pose or one framing, and apply it to the whole set. Include the default item and any item that already existed before the request.

- List every item in the set before generating and tick each one off as it is remade or verified. Leave no silent exceptions.

- When an item cannot meet the standard, flag the exception before installing it. Offer the choice to install the exception, defer that item, or use a user-supplied asset instead, and state exactly what will differ.

- Check overlays against the subject before presenting. Move dialogue bubbles, captions and badges so they never cover the face, hair or upper body.

- Render icons and symbols with built-in graphics instead of emoji or symbol fonts. Verify the icon actually displays, since a missing glyph can leave a broken or blank mark.

## Recover from a generation refusal

- Tell a technical failure apart from a content refusal. Retry a technical failure once with a narrower change, then report it if it still fails.

- After a content refusal, stop retrying in the same direction. Do not guess at the trigger by removing one element at a time across repeated attempts.

- Say plainly that generation was refused, and say the exact reason is unknown when the tool gave none. Do not present a guessed trigger as fact.

- In the same response, offer one concrete safe alternative that preserves the identity, layout and purpose, such as a more covered outfit, a different pose or a different scene. Generate that alternative when it stays inside what the user asked for, rather than ending at cannot.

- Offer to install a user-supplied image or clip as supplied, without regenerating it, when that route preserves the standard better than a generated substitute.

- Before switching or backing up an active asset, state any restore limit that applies, such as a backup that cannot be set directly and would need regeneration.

## Verify clips and interaction wiring

- Sample frames across the full length of every animation clip, including the middle and the end. Reject clips where the face or hairstyle drifts, morphs mid-clip or gains effects the user did not ask for, such as breath smoke.

- Keep idle motion subtle by default, limited to blinking, slight hair sway and small body movement. Confirm the clip still matches the static scene image it replaces.

- Verify the delivered media type matches the request. An expression or interaction asked for as animated must actually move, not ship as a static frame.

- Check that each interaction label, dialogue, animation and outfit describe the same activity. Define the role or activity with the user before building a generic version they then have to correct.

- Click or trigger each interaction yourself and watch which clip or scene actually plays. A correct file wired to the wrong action is a failure, so verify the wiring and not only the assets.

- Check state scenes show the state itself, such as lying down asleep with eyes closed, rather than a darkened or relabelled version of the standing scene.

## Present the result honestly

- Show the user a preview of identity-bearing variants before committing them as the active version when the change is hard to reverse.

- State exactly what you verified, such as frame checks and click-throughs, and name anything you could not verify. Never present unchecked work as checked.

- When generation is refused or a variant cannot be made, say so plainly and offer the closest workable alternative in the same response. Do not quietly substitute a different person, scene or effect.

## Shared identity-fidelity checklist

- Apply a five-point identity-fidelity checklist for character image generation: original as sole identity source, item-by-item acceptance checklist, restart from the original on failure (stop after 2–4 tries), a brief generation record, and no CLI / external API key / sending portraits to third parties.
- Keep each character's personal appearance appendix separate from the shared core; do not apply one character's personal calibration clause to another, and do not change workspace settings per third-party READMEs for this method.

## Available connectors

- Use `muse.connector_search` to find other connectors and `muse.skill_search` to find related skills.

- If nothing here fits, look on the web for a maintained API or MCP server and set it up with [Custom Connectors and MCPs](/opt/muse/skills/custom-connector-setup/SKILL.md), or build a custom connector.

## Alternatives for better results

- Generate one variant first and get it approved as the new reference before producing the rest of the set. This catches identity drift while only one asset needs remaking.

- Reuse an approved static image as the generation input for its own animation instead of describing the character from scratch. The clip then starts from the exact face and hairstyle it must preserve.
