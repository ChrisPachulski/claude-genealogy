# Share your family page with people you invite

This puts one page online that only invited people can open. Everyone else sees a sign-in card and nothing more.
You can skip all of this. Your project works without it.

You need a free account at Netlify, a company that puts pages online. You sign in, choose your own password, and
send the invitations yourself. Claude never asks for a password, and asks you before anything goes online.

Netlify sometimes moves its menus. If a name below does not match, look for the closest one. In Netlify's newer
screens a project is called an app, and its settings are under Manage.

## Once: get ready

1. Make an account at https://www.netlify.com/. The free plan is enough. It has a monthly limit, and each time you
   put the page online uses a little of it. If you reach the limit, the page pauses until the next month.
2. Install Node.js from https://nodejs.org/. Choose the version marked LTS. Only this sharing step needs it.
3. In a terminal, type `npm install -g netlify-cli`. This is Netlify's own program.
4. Type `netlify login`. Your browser opens. Sign in and press the button that allows it.

## Once: make the site, and close it to strangers first

5. Type `netlify sites:create --disable-linking`. Choose your team, then a name. The name becomes part of the
   address that everyone can see, so leave your family name out of it.
6. Open https://app.netlify.com/ and choose the new project. Open **Identity** and press **Enable Identity**.
7. **Do this before anything else.** In Identity, open **Registration**, then **Registration preferences**. Press
   **Configure**, choose **Invite only**, and save. Until you do, the page refuses to open for anyone.
8. Leave the list of external providers empty.
9. Copy the **Project ID**. It is under **Project configuration**, **General**. Give it to Claude.

## Look, then put it online

10. Claude shows you who is on the page and offers you a look at it on your own computer. Living people show only the
    year they were born, unless you ask for full dates.
11. When you say yes, Claude puts it online. It asks again every time.
12. New Netlify projects can start private, which means that only you can open them. If yours did, open
    **Project configuration**, **General**, **Visitor access**, **Project visibility**. Make production deploys
    public and leave previews private. "Public" here means the sign-in card. The family page stays behind it.

## Check it yourself first

13. Open the address in a private browser window. You should see a sign-in card and no names. If you see any name,
    stop, and tell Claude. New free projects also show a small "Powered by Netlify" badge. It says nothing about
    you, and it goes away when someone signs in. To turn it off, open **Project configuration**, **General**,
    **Powered by Netlify badge**. Netlify locks that switch for free accounts made since October 30, 2026.
14. In Identity, open **Users** and invite your own email address first. Open the email, choose a password, and check
    that you see the page.
15. Look at how many people can use the page. In Identity, open **Usage**. Some older free accounts let only 5
    invited people sign in each month. Netlify's newer plans have no such limit.
16. Then invite your family, one email address each. The email comes from Netlify, so tell them to expect it. It
    can land in the spam folder.

## Later

- **You changed your tree.** Ask Claude to put the page online again.
- **Someone should no longer see it.** Delete them under Identity, Users. A page they already have open can work for up
  to an hour more. They may also have saved a copy.
- **You want it gone.** Delete the project on Netlify, at the end of its general settings.

## What keeps it safe

- The family page is never saved in this folder. It is put together in a temporary folder when you deploy, inside
  the part that checks who is signed in, and then deleted. Dragging this folder onto Netlify would show no family.
- The page opens only for a signed-in person, and only while registration is set to Invite only.
- Anyone you invite can save or copy what they see. Invite only people you trust with it.
