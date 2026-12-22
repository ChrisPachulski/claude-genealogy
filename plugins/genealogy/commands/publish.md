---
description: Prepare genealogy output for publication after evidence and privacy gates.
argument-hint: "[project or output target]"
disable-model-invocation: true
---

Load and follow the `genealogy:genealogy` skill. Route this command to its `publish` phase, passing `$ARGUMENTS` unchanged.

## Ask who should see it

Unless the user has already said, ask this one question:

> Who should be able to see your family page?
> 1. Anyone on the web. It shows only people whose death you have a record for.
> 2. Only people you invite. It can show everyone, including the living. They sign in to see it.

For 1, follow the sections below. For 2, go to "A page only people you invite can open" at the end. The two are
separate: neither one changes the other, and the user can have both.

## Keep to these rules

Treat `publish/` as wholly tool-owned, disposable generated output. A publish may remove or replace
all regular index/raster files there. Preserve and report nonallowlisted artifacts and symlinks;
never follow them. Tell the user not to store hand-authored files in `publish/`.

## Who appears on the page

A page on the open web shows only people whose death is proved by a cited record. Everyone else is left out,
with every link, story, photo, open question, and source that belongs only to them. `--leave-out-living` does
this in a copy. `data/tree.json` is not changed. Use it unless the user wants publishing to stop when anyone in
the tree is not cleared.

If the bundle says that nobody can be shown yet, tell the user plainly: a record of a person's death is what
lets that person appear. Offer to add one. When a record is found, cite it on the death, set that death to
`primary` or `secondary`, and set the person's privacy to `public`. Never do this without a record.

## Check the words first

Resolve the project root and inspect source-specific rights. Then list the people named in public text
whom the tree does not show as dead, and every long number, address-like phrase, and online handle:

```sh
python3 "${CLAUDE_PLUGIN_ROOT}/scripts/privacy_scan.py" "/absolute/project/data/tree.json" --names --leave-out-living
```

Show the user every person on that list with the sentence that names them, and ask them to confirm that
each one is dead. Show every contact detail the same way, and ask them to confirm that none belongs to a
living person. Skip entries that are plainly places, record titles, or archive references, and say which
ones you skipped. Never confirm a person yourself. If anyone is living, a detail is private, or the user
is not sure, take it out of the text and run the list again. Do not bundle until the user has confirmed
the list.

The last part of the list holds every place where a word from the name of someone left out is still on the page:
in a title, a web address, the name of the project, or any other text. Show each one to the user and ask
whether it points at that person. A surname can also be an ordinary word, so these places do not stop the page.
Where it does point at them, offer another wording. A nickname that is nowhere in the tree cannot be found this
way, so ask whether the text uses any.

`LIVING_PERSON_NAMED` means that text about someone who has died also names a person who was left out. Show the
user the sentence and offer a wording without the name. Change it only when they agree.

## Build and check the page

Then run this installed sequence without changing the output target. For a tree where nobody is left out, drop
`--leave-out-living` from every command:

```sh
python3 "${CLAUDE_PLUGIN_ROOT}/scripts/tree_validate.py" "/absolute/project/data/tree.json"
python3 "${CLAUDE_PLUGIN_ROOT}/scripts/privacy_scan.py" "/absolute/project/data/tree.json" --leave-out-living
python3 "${CLAUDE_PLUGIN_ROOT}/scripts/coverage_check.py" "/absolute/project/data/tree.json" --json
python3 "${CLAUDE_PLUGIN_ROOT}/scripts/bundle.py" "/absolute/project" --output "/absolute/project/publish/index.html" --leave-out-living
python3 "${CLAUDE_PLUGIN_ROOT}/scripts/privacy_scan.py" "/absolute/project/data/tree.json" --publish-dir "/absolute/project/publish" --leave-out-living
```

The bundle prints how many people were left out, who they are, and why. Read that list to the user. It is for
their eyes only: never put it in `publish/`, a commit message, or anything that is shared. Its last lines count the
places that still hold a word from the name of someone left out. If the user has not gone through that list, go
back and do it before you ask for approval.

The privacy scan misses some leaks, and the list can miss a lone unfamiliar first name or an oddly
written contact detail. Before asking for approval, read every public summary, note, and story for
living people and their contact details, and show the user anything doubtful.

Coverage gaps are reported, not invented away. Any validation, privacy, media-metadata, rights, or
recipe-specific redistribution failure blocks publication and retires stale generated output. Show
the exact public snapshot and obtain explicit approval before any deployment.

## A page only people you invite can open

This is optional. It needs a free Netlify account, Node.js, and the Netlify program. Nothing else in this plugin
needs them. The user makes the account, signs in, chooses passwords, sends the invitations, and approves every
deploy. Never ask for, type, or read a password or a token. Never sign in to Netlify for them.

1. Set it up and check the page. This puts nothing online:

   ```sh
   python3 "${CLAUDE_PLUGIN_ROOT}/scripts/share_privately.py" "/absolute/project"
   ```

   Read the list of living people to the user. Anyone without a record of their death counts as
   living, however long ago they were born. Living people show only the year they were born. Add
   `--full-dates` only when the user asks for it. If something blocks the page, show the text and fix it with
   them. Never look for a way around the check.
2. Read `private-share/STEPS.md` in the project and take the user through it, one step at a time. Registration must be
   set to **Invite only** before anyone is invited. When they have the Project ID, save it with
   `--site PROJECT-ID`.
3. Offer a look at the page on their own computer with `--look`, and give them the address it prints.
4. Before every deploy, say how many people and how many living people are on the page and which site it goes to,
   and ask. Only after a clear yes, run it with `--deploy live`. A yes for one deploy is not a yes for the next.
5. After the first deploy, have them open the address in a private window. They should see a sign-in card and no
   names. If they see a name, stop and tell them to delete the project on Netlify.

The page with living people is never saved in the project. Only this script can put it online, inside the function
that checks who is signed in. Do not write it to a file, and never run `netlify deploy` by hand.
