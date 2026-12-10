---
name: screenshots
description: Capture real screenshots of what a frontend pull request (envoyai-web, envoyai-chrome-plugin, envoyai-chat-ui) changes on screen, or of the emails a backend pull request changes, rendered by the PR's own code with example data, before and after; post them on the PR's Linear ticket, point the PR body's Screenshots section at them, and copy them to ~/Downloads for Aakif to drop into the PR description himself. Runs on its own at the end of /pickup and of an /address-review round that changed the UI or an email. Use when the user asks for screenshots on a PR, or to add or refresh them.
---

Target: $ARGUMENTS. A PR number or URL is that PR; a Linear key (`ENG-1234`) or URL means every open frontend PR for that ticket, and every open backend PR for it that changes an email. A bare number is looked up in `envoyai-web`, then `envoyai-chrome-plugin`, then `envoyai-chat-ui`, then `envoyai-backend` (ask if two match). Nothing means the PR this conversation is about (`Shared skill arguments` in `~/.agents/AGENTS.md`). A backend PR is shot only for the emails it changes (Backend emails, below; Aakif's call, 2026-12-10); one that changes no email has no screens here: say so and stop, with no comment and no Screenshots section.

Flow: `/pickup` runs this right after it opens a frontend draft PR or a backend one that changes an email, and `/address-review` after a round that changed something on screen or in an email; `/impact` uses its Capture section for its page. Its only writes are one comment on the PR's Linear ticket (a comment needs no approval), the PR body's Screenshots section, and a local copy of the files in `~/Downloads/pr-screenshots/`. Screenshots are never committed or pushed anywhere, not to a checkout, the PR branch or any other branch (Aakif's call, 2026-11-17). The team wants every PR description to carry that PR's own images, not only a link to the ticket (Myles and Saumil, 2026-11-25), and GitHub cannot show Linear's images (they need a Linear login), so Aakif uploads them to the PR description by hand: this skill puts the files in Downloads and its report reminds him (his call, 2026-11-25). Anything posted is plain professional English whatever the chat voice.

## Which screens

Read the PR's diff and its ticket. Every page, panel, dialog, setting, card, email or state the change adds or alters gets a screenshot, each in the state that shows the change (the new toggle on, the empty state, the error, the state after a click), scoped to the part that changed (the panel or dialog, not the whole window) unless the layout itself is the change. "After" always; "before" too, captured at the PR's base, when the screen existed.

A frontend PR that changes nothing anyone sees (a refactor, tests, types, an API client) posts no comment; its Screenshots section says "No visible change." and the report says why.

## Capture

Every screenshot is the real screen, rendered by the PR's own code. Never draw a mockup or recreate a screen in HTML; a screen that could not be captured is listed as not shown, with why. Save the PNGs to `~/.agents/state/screenshots/<repo>-<pr>/` (or the folder the caller names), named `<n>-<slug>-before.png` / `-after.png`.

- Web (`envoyai-web`): its Playwright setup runs the real app with no backend (`e2e/README.md`: mock tier, `mockLoggedIn` in `e2e/support/mock-api.ts`, `test` from `e2e/support/fixtures.ts`, `appPath()` for the `/app` base path).
  1. Make a throwaway checkout of the PR's head: `git -C ~/dev/envoyai-web fetch origin <head> && git -C ~/dev/envoyai-web worktree add --detach ~/dev/.claude/worktrees/shots-web-<pr> <head sha>`, then `cp -Rc ~/dev/envoyai-web/node_modules` into it (a copy-on-write clone, never a symlink: vite refuses files reached through a link). When the change lives in chat-ui, build the chat-ui PR's head and link it the way `CHAT_UI.md` says. When it does not, install the chat-ui that web's own CI and deploy run on: they install the `next` release channel over the lockfile (the "Install compatible @envoyai/chat-ui from next" step in `.github/actions/setup/action.yml`), so the code can import what neither the lockfile's version nor the `latest` tag has yet (2026-12-07: lockfile and `latest` 1.35.0, `next` 1.36.0, and the code imported `EscalationReplyCard`, new in 1.36.0, so every page rendered "500 Internal Error"). The clone's `node_modules/@envoyai/chat-ui` is usually a link to `~/dev/envoyai-chat-ui` (`/spotlight` links it): remove the link (the link only, by its full literal path), then run that setup step's own command in the throwaway checkout (today `npm install --no-save "@envoyai/chat-ui@npm:@envoy-ai/chat-ui@next"`). Then delete the clone's `node_modules/.vite`, which was built against the linked copy. The base checkout in step 4 gets the same treatment, with the command its own setup action names.
  2. Write one throwaway spec there, `e2e/zz-shots-capture.spec.ts` (never committed): sign in a mock admin, stub every `/api/*` call the page makes with example data shaped like the real responses (reuse the mocks in the PR's own e2e specs when it has them; the generated API types say the shapes), drive the page into the changed state, and save `locator.screenshot()` PNGs at a 1280×800 viewport.
  3. Run it: `npx playwright test e2e/zz-shots-capture.spec.ts --reporter=line` from that checkout (it boots its own dev server on port 5174; one run at a time). Look at every PNG and fix the spec until each shows the intended state; a blank or error page is a broken spec, not a screenshot.
  4. For "before", run the same spec in a throwaway checkout of the PR's base sha.
- Chat-ui (`envoyai-chat-ui`): it has no app of its own, so it is shown through every host that renders the changed component (grep each repo's `src` for the component's name): the web page as above, and the extension sidebar as below, each with the chat-ui PR's build in place of the published one. Label each shot with its host ("Extension sidebar › Offers", "Load Details › Offers").
- Extension (`envoyai-chrome-plugin`): the real extension build, loaded into headless Chromium by Playwright (proven 2026-12-03, after plugin#349 added Playwright). Its API is a local server answering with example data, a signed-in user is put into the extension's storage, and a fake TMS page served from that same server makes the real sidebar inject itself, chat-ui load workspace and all.
  1. Make a throwaway checkout of the PR's head: `git -C ~/dev/envoyai-chrome-plugin fetch origin <head> && git -C ~/dev/envoyai-chrome-plugin worktree add --detach ~/dev/.claude/worktrees/shots-ext-<pr> <head sha>`, `cp -Rc ~/dev/envoyai-chrome-plugin/node_modules` into it, then run `npm install --no-audit --no-fund` in the clone: the main checkout's packages fall behind its lockfile (on 2026-12-03 they had no Playwright and an older chat-ui). If the clone's `node_modules/@envoyai/chat-ui` is a link, remove the link (the link only, by its full literal path) before installing, so npm never writes through it. When the change lives in chat-ui, `npm run build` in a throwaway checkout of the chat-ui PR's head, then `npm install --no-save "@envoyai/chat-ui@file:<that checkout>"` and `rm -rf node_modules/.vite` in the clone (the way `CHAT_UI.md` does it).
  2. Build it pointed at the fake API: `VITE_API_URL=http://127.0.0.1:47123 VITE_APP_URL=http://127.0.0.1:47123/app npx wxt build --mode development` (it writes `.output/chrome-mv3-dev`; the port is baked into the build, so it must match the spec's). That origin is a granted host in the build, which is why the sidebar injects into the fake TMS page.
  3. Copy `~/.agents/skills/screenshots/extension-capture.spec.ts` to `e2e/zz-shots-capture.spec.ts` (never committed). Edit only its example data (the `API` map: `METHOD /path` to a JSON body, shaped like the real responses; the web e2e mocks and the generated API types say the shapes) and its test body: drive the sidebar into the changed state with ordinary locators (they reach into the sidebar's shadow root) and shoot it with `shootSidebar`, or open the popup with `openPopup`. Opened as a page, the popup reads itself as the current site, so it shows "Connect this site" whatever the change.
  4. Run it: `SHOTS_OUT=<folder> npx playwright test e2e/zz-shots-capture.spec.ts --reporter=line` from that checkout (one run at a time: the port is fixed). It prints every API call it did not answer; a screen showing "not mocked", "Nothing to see here" or an empty panel that should have data names the call to add. Look at every PNG and fix the spec until each shows the intended state.
  5. For "before", repeat steps 1 to 4 in a throwaway checkout of the PR's base sha (its own build).
  Not capturable, so listed as not shown: the desktop notification banners (the operating system draws them) and the toolbar icon and its badge (not part of any page). For a badge change, read the badge from the service worker in the spec (`chrome.action.getBadgeText({})`) and quote it in the Not shown line.

- Backend emails (`envoyai-backend`): any email the PR's diff changes the look or the words of (a notification or escalation email, the callback email, an award or handoff email, any layout in `envoy/notifications/email_template.py` or another renderer), one shot per state that shows the change (with and without the optional facts it shows, the empty case).
  1. Head: the PR's own worktree when it sits on the head sha with nothing uncommitted, else a throwaway checkout. Base: `git -C ~/dev/envoyai-backend worktree add --detach ~/dev/.claude/worktrees/shots-backend-<pr>-base <base sha>`, then copy `secrets/*.json` from the main checkout into it and link `ejson-keys` to the main checkout's by its absolute path.
  2. Write one render script in the scratchpad, never in a checkout: import the function the code calls, feed it example data the way its tests do (import the test module's own helpers when it has them: the same script then renders base and head alike), and write one `<n>-<slug>.html` per state. Where a value the email shows is built before the renderer (a lane, a carrier line), build it the way that checkout's caller does. Use made-up names and numbers, never a real carrier, load or phone from production.
  3. Run it from each checkout's root into its own folder: `ENVIRONMENT=test poetry run python <script> <out>/<base|head>` (the shared venv imports the checkout the process starts in; never `PYTHONPATH`).
  4. Shoot them: `node ~/.agents/skills/screenshots/email-capture.mjs <out>/base <png dir> before`, and the same with `head` and `after`. It loads Playwright from `~/dev/envoyai-web` by path, so no file goes into any checkout, and shoots the email's own card at 680 px wide.
  5. Look at every PNG. When the PR also changes the plain-text body, quote its changed lines in the ticket comment under that state's shots.

Remove every throwaway checkout when done (`git worktree remove --force <path>`: they hold nothing but the throwaway spec).

## Post them on the ticket

The ticket is the key in the PR's title or branch. A PR with no ticket gets nothing posted: list the file paths in the report and stop.

Upload each PNG on its own, finishing one before preparing the next: the Linear tool's `prepare_file_upload` (filename, `image/png`, the exact size from `stat -f%z <file>`), then straight away `curl -sS -o /dev/null -w '%{http_code}' -X PUT --data-binary @<file>` to `uploadRequest.url` with every header in `uploadRequest.headers` sent verbatim. The signed URL dies after 60 seconds and anything but a 200 means the upload failed: prepare that file again. Keep the markdown each upload returns.

One comment per PR on the ticket, updated in place on a later run: look for it with `list_comments` by its first line, then `save_comment` with its `id` to replace it, or without one to create it:

```
Screenshots: envoyai-web#980 at <head sha, 12 characters> (example data)

**Load Details › Offers, a held offer**
Before:
<image markdown>
After:
<image markdown>

Not shown: <screen> (<why>)
```

Label every screenshot with where it is in the app; a backend PR's comment names its repo the same way (`Screenshots: envoyai-backend#3390 at …`) and labels each shot with the email and the state ("Callback email, a call that named no load"). Leave out the Before line for a new screen and the Not shown line when everything was captured.

## Point the PR body at it

Read the body (`gh pr view <pr> --json body,url`). Replace its `## Screenshots` section (up to the next `## ` heading, or up to the attribution line) or, when it has none, add one just above the attribution line (else at the end):

```
## Screenshots

Screenshots of <the screens, in a few words> are on the Linear ticket: [<KEY>](<comment url>).
```

The comment URL is the one `save_comment` returns, else the issue URL plus `#comment-<first 8 characters of the comment id>`. Write it with `gh pr edit <pr> --body-file <file>`; nothing else in the body changes.

Without a Linear upload tool (a client whose Linear tools are read-only), keep the files, list their paths, and say the ticket and the body were not updated.

## Hand them over for the PR description

Copy every PNG this PR's comment shows into `~/Downloads/pr-screenshots/<repo>-<pr>/` (for example `envoyai-web-1024`), keeping the captured names so they sort in the order the comment shows them. A later run empties that folder first, so it only ever holds the current set. Several PRs on one ticket each get their own folder with their own images, even when they share screens (a chat-ui component goes in the chat-ui folder from every host it was shot in, and in each host PR's folder from that host). A PR with "No visible change." gets no folder.

## Report

```
#<pr> screenshots — <n> posted on <KEY> (<comment url>)
- <label>: before + after | after only | not shown (<why>)
body: Screenshots section added | updated | "No visible change."
downloads: ~/Downloads/pr-screenshots/<repo>-<pr>/ (<n> files)
```

End the reply to Aakif with the reminder, one line per PR: drag the files in `~/Downloads/pr-screenshots/<repo>-<pr>/` into #<pr>'s description on GitHub, under its Screenshots heading.
