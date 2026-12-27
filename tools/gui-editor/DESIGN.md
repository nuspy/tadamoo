# GUI editor

A tool of the owner, never packaged (`compile_and_package.ps1` and `release-linux.yml` remove `tools/gui-editor`). What it saves is part of TaDaMoo.

Open it: double-click `Apri-editor.cmd`. It starts this source tree with a pretend model and its own data folder (`%LOCALAPPDATA%\TaDaMoo-gui-editor`), beside the installed TaDaMoo, and opens the browser.
Any TaDaMoo started from a source tree that has this folder shows the button too.

- Shipped: `serve/web/layoutdata.js` (tab tree, columns, places) and `serve/web/custom.css` (the last sheet), both written by Save; `serve/web/layout.js` applies the first, with hooks in
  `cardtabs.js`. An empty layout changes nothing.
- Not shipped: `editor.js`, `editor.css`, `editor_server.py`, `open_editor.py`. `serve/gui_editor.py` offers them only where this folder exists, and never on the listener for phones.
  Each save keeps the files it replaces in `history/` (not in git).
- Tabs: one tree of any depth. Node ids: `v:VIEW`, `s:GROUP/PAGE`, `e:PAGE#CONTAINER`, `=NODE` (a tab's own content, once it holds others). Page nodes never move in the DOM; `openPage` and links keep working.
- Columns, per page (all containers together) or per container: fixed, dynamic by least width, or by thresholds. Places are kept per number of columns (`at`).
- Pieces inside a block: `order`. Names of blocks are independent of the language where the text is in `i18n.js` (`#id`, `t:key`, else `x:TAG:text`).
- Styles: `selector { property }` rules or `:root` variables, plus the whole sheet as text.
- While editing the pages' own controls do nothing, and no dialog opens.
- Limit: pages that TaDaMoo draws as one whole (Chat, Monitor, Plans, Cron, Canary) have no containers to arrange; their tabs and styles can be changed.
