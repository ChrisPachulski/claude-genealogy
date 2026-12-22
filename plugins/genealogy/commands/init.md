---
description: Start a family history project from a tree file, a spreadsheet, or what you remember.
argument-hint: "[your tree file, your spreadsheet, or nothing]"
disable-model-invocation: true
---

Load and follow the `genealogy:genealogy` skill. Route this command to its `init` phase, passing `$ARGUMENTS` unchanged.

The person may never have used a command line. Use short, plain sentences and ask one question at a time.
Read [the starting guide](../skills/genealogy/references/starting-a-project.md) before you begin. It holds
the export steps for each service, the spreadsheet headings, and the interview.

## Find out what they have

If `$ARGUMENTS` is empty, ask this and nothing else:

> What do you have to start with?
> 1. A family tree on a website or in a program, such as Ancestry, MyHeritage, or Gramps.
> 2. A spreadsheet or a list.
> 3. Only what I remember.

Otherwise:

- A file ending in `.ged` or `.zip` is choice 1. A file ending in `.csv` is choice 2.
- "From memory", or anything like it, is choice 3.
- The word `sample` means they want to try the commands on made-up people. See the last section.
- A folder that does not exist yet is where the project goes. Ask the question above.
- Anything else is the goal of their research. Keep it, and ask the question above.

## Choose the folder

Use the folder they named. If they named none, use `family-history` in their home folder, or
`family-history-2` if that exists, and tell them the full path. The folder must not exist yet and its
parent must exist. Never merge into, replace, or delete a folder.

## 1. A tree file

If they do not have the file yet, give them the export steps for their service from the guide. They do the
export themselves. Never sign in, click, or download for them. When they have the file, tell them they can
drag it into this window to fill in its location. Then run:

```sh
python3 "${CLAUDE_PLUGIN_ROOT}/scripts/import_family.py" "/absolute/path/to/tree.ged" "/absolute/path/to/new-project"
```

The first person in the file becomes the starting person. If they want another one, add
`--start "Full Name"`. The `.zip` that Ancestry sends works as it is.

## 2. A spreadsheet

Ask them to save it as CSV, then run the same command with that file. The guide lists the headings it
understands. If the summary says that two people share a name, show them the rows and offer to add an
`id` column to a copy of their file. Never choose between two people for them.

## 3. Only what they remember

Follow the interview in the guide. Ask one short question, wait, and write the answer down before the next.
"I don't know" is a normal answer: write it as `I don't know`, and it becomes an open question. Then run:

```sh
python3 "${CLAUDE_PLUGIN_ROOT}/scripts/import_family.py" "/absolute/path/to/answers.csv" "/absolute/path/to/new-project" --from-memory
```

## Afterwards

1. If the command says "Nothing was created", tell them why in one sentence and what to do next.
2. Tell them the title it chose, and offer to change it (`project.name` in `data/tree.json`). Then tell them
   what came in, using the numbers the command printed. Do not add to them. Name every impossible
   fact and everything under "Please check".
3. Say that everyone is treated as living, that nothing can be published yet, and why: a file or a memory is
   a claim, and a record is what proves it.
4. Start the preview for them from the project folder with `python3 serve.py`, in the background, and give
   them the exact address it prints. If port 8000 is busy, add `--port 8001`.
5. Fill in `.planning/RESUME-HERE.md` with their goal, the numbers, and the first open question.
6. Offer the first of the three questions as the next step.

Keep `data/tree.json`, `research/`, `.planning/`, and `img/` private.

## A sample to practise on

For `sample`, create a project with two made-up people:

```sh
python3 "${CLAUDE_PLUGIN_ROOT}/scripts/init_project.py" "/absolute/path/to/new-project"
```

Do not copy files by hand or use a path from a source checkout for any of these commands.
