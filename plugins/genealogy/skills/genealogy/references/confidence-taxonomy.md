# Confidence taxonomy

Use only the tree schema labels below. Confidence describes the cited support for one event or relationship claim, not overall belief in a person.

| Label | Use |
| --- | --- |
| `primary` | The cited original or authoritative record directly supports the claim. Primary identities and events need such a source in their claim-local citations with the relevant person ID in `supports_people`; a primary relationship edge additionally needs a cited source whose `supports_relationships` list explicitly contains that edge ID. |
| `secondary` | A derivative source or indirect evidence supports the claim, with limitations recorded. |
| `hypothesis` | Evidence suggests the claim, but identity, relationship, or contradiction work remains. |

Represent an unresolved endpoint with an unknown relationship and wall, not a fourth confidence value.

## Prevent confidence laundering

- Do not upgrade an index, transcription, copied tree, or repeated assertion merely because several sites repeat it.
- Do not transfer confidence from a person's vital event to an identity match or relationship edge.
- Do not average conflicting claims into certainty. Preserve each claim, citation, and conflict.
- Downgrade or reopen a claim when its locator cannot be reproduced or its primary image contradicts the extraction.
- Record each source's layer. A source ID attached to an unrelated claim is not direct support and must not satisfy the primary gate.
- Do not publish a person from a death hypothesis. Public status requires a `primary` or `secondary` death claim whose cited source explicitly supports that person ID.
