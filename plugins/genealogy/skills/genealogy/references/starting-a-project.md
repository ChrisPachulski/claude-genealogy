# Starting a project

There are three ways in. Each one ends with a project the person can look at straight away. They can give a
tree file, give a spreadsheet, or answer questions. `import_family.py` does the work for all three.

## What an import does and does not claim

- Every person, date, and link gets confidence `hypothesis`. A tree file or a memory is a claim, not proof.
- Every claim cites one source, `source-import`, which says what the file or conversation was and when it came
  in. Its layer is `derivative` for a file and `other` for a conversation. Never raise either one.
- Sources named in the file are kept in the person's notes as "Lead to check". Look each one up, add it as its
  own source, and only then raise the confidence of the claim it proves.
- Everyone has privacy `living`, including people the file says have died. Change it only after a record of the
  death is cited. The summary counts them separately, so the person can see who may really be living.
- A name that appears twice is two people until someone shows otherwise.
- The original file is copied unchanged into `research/imported/`. Beside it are `import-summary.txt`, with every
  open question, and `not-brought-over.txt`, with the line or row number of everything left out.
- Export to GEDCOM is not supported.

An imported project can be previewed with `python3 serve.py` as soon as the tree is valid. The privacy scan
lists everyone as `PERSON_NOT_PUBLISHABLE`. That stops publishing, which is right. It does not stop the
private preview.

## 1. Getting a tree file out of a service

The file is called a GEDCOM and its name ends in `.ged`. The person does this themselves, in their own browser
or program. Never automate any of these sites. Photos do not come with the file.

These steps come from each service's own help pages. Menus change, so open the help page if a step does not
match.

| Service | What to do |
| --- | --- |
| [Ancestry](https://help.ancestry.com/hc/en-us/articles/53933352542867-Uploading-and-Downloading-Trees) | Open your tree. Click the tree name at the top left, then Tree Settings. Click Export tree, wait, then click the download button. You get a `.zip` file, which you can use as it is. Only the owner of a tree can do this. |
| [MyHeritage](https://www.myheritage.com/help/en/articles/12851866-how-do-i-download-export-a-gedcom-file-of-my-family-tree-from-my-family-site) | Choose Family tree, then Manage trees. Click Export to GEDCOM beside your tree. MyHeritage emails you a link to the file. |
| [Findmypast](https://www.findmypast.com/help/articles/206598369-how-do-i-download-my-family-tree-from-findmypast) | Choose Family Tree, then View all trees. Point at your tree and click the export icon, between the settings and bin icons. |
| [Geneanet](https://en.geneanet.org/help/how-to-export-your-geneanet-family-tree) | Choose Family Tree, then Import/Export a GEDCOM File, then the export option at the side. Choose UTF-8. |
| [Geni](https://help.geni.com/hc/en-us/articles/229705167-How-can-I-export-my-GEDCOM) | Open a profile. Click Actions, then Export GEDCOM. |
| [WikiTree](https://www.wikitree.com/wiki/Help:GEDCOM) | Open the page Special:DownloadGedcom. Choose a starting person, and ancestors or descendants. A large file is emailed to you. |
| [FamilySearch](https://www.familysearch.org/en/wiki/GEDCOM) | The shared Family Tree has no export of its own. A partner program like RootsMagic or Legacy can copy your part of it to your computer. Then export from that program. |
| [Gramps](https://gramps-project.org/wiki/index.php/Gramps_6.0_Wiki_Manual_-_Manage_Family_Trees) | Choose Family Trees, then Export, then GEDCOM. |
| RootsMagic | Open the Files page. Choose Export Data, then GEDCOM File. In older versions choose File, then Export GEDCOM. |
| [Family Tree Maker](https://support.mackiev.com/572636-Export-and-Import-of-GEDCOM-Files-in-Family-Tree-Maker) | Choose File, then Export. Pick Entire file and the output format GEDCOM. |

If the program offers to leave out or hide living people, the person can choose. A file with those names removed
shows gaps near the start.

## 2. Spreadsheet headings

Save the sheet as CSV. In Excel choose File, then Save As, then "CSV UTF-8". In Google Sheets choose File, then
Download, then "Comma Separated Values". The first row holds the headings. Only a name is needed:

```csv
name,born,died,father,mother,partner,notes
Rose Kestrel,1988,no,Tom Kestrel,Zoe Marrow,,Likes boats
Tom Kestrel,about 1948,2001,,,Zoe Marrow,
Zoe Marrow,I don't know,no,,Hester Marrow,,
```

- Many other headings work: full name, first name and surname, birth date, birth place, dad, mum, spouse,
  husband, wife, stepfather, adoptive mother, maiden name, buried, and how known.
- A heading it does not know goes into the person's notes, and the summary says so.
- Phone numbers, emails, home addresses, identity numbers, and passwords are left out, also when they are
  written inside a note. The rest of the note is kept, and `not-brought-over.txt` gives the row.
- Write dates in any form. "About 1948" and "1850s" are fine.
- In the died column, "no" or "still living" means living. "Yes" means dead, date not known.
- Put a semicolon between two partners.
- Add an `id` column when two people share a name. Give each row its own number, and use that number instead of
  the name in father, mother, and partner.
- A parent or partner without a row of their own is added by name.

## 3. The interview

Ask one short question at a time and wait. Accept any form of answer, and never press for more. Do not ask for
phone numbers, addresses, health, or anything the person seems unwilling to say about someone living.

1. "Who should the tree start with: you, or a child in the family?" Then their full name.
2. For each person, one at a time: "When was NAME born?" "Where?" and, for parents and grandparents, "Is NAME
   still living?" If not, "When did they die?"
3. "How do you know that?" Ask once for each person, not for each fact. Good answers are "she told me", "it is on
   the gravestone", or "I think so".
4. "Who was NAME's mother?" then "Who was NAME's father?" Ask what name the mother was born with. Take what they
   call a parent as the answer, and use `adoptive mother` or `stepfather` when that is what they say.
5. Go up one generation at a time: the starting person, then parents, then grandparents. Stop at grandparents
   unless they want to go on. Say they can stop at any time.
6. "Is there a family story, or a paper or photo someone keeps, that would help?" Put the answer in notes.

Write the answers to `family-answers.csv` beside the new project folder, and save after each person, so that
stopping early loses nothing. If a file of that name exists, choose another name. Use these headings:

```csv
id,name,born,birth place,died,death place,father,mother,adoptive father,adoptive mother,stepfather,stepmother,partner,notes,how known
```

- Give everyone an id: p1 for the starting person, then p2, p3, and so on. Use ids in every parent and partner
  column, so that two people with one name stay apart.
- Write the person's own words. Do not tidy a date, guess a year, or fill a gap.
- Write `I don't know` when that is the answer. Leave a cell empty only when the question was not asked.
- If a parent's name is not known but something else is, give the parent a row with the name `I don't know`.
- Read the list back before importing it, and correct what they ask you to.

After the import, the project holds its own copy of the answers. Tell the person where the first copy is and
let them decide whether to keep it.
