# GUI editor (design, not built; waiting for the owner's approval)

A tool of the owner, never packaged (`tools/gui-editor` goes in `$ExcludeFromPackage` and in the Linux package's exclusions). What it saves is part of TaDaMoo.

- Result files, shipped: `serve/web/layout.json` (tab tree, order, columns, places) and `serve/web/custom.css` (loaded last). A small shipped `layout.js` applies them.
- Editor, not shipped: page scripts and the save route live here; the server offers them only when this folder exists. Each save keeps the one before.
- Bar: Edit, Undo, Redo, Save (n changes), Exit. Nothing is kept before Save. While editing, the controls of the pages do nothing.
- Tabs: today two levels in `subtabs.js` GROUPS and a third made by `cardtabs.js` from the containers. They become one tree of any depth; a leaf is (view, sub, container),
  shown with the existing hide/show, so moving a tab does not move page nodes. Hovering a tab for 0.5 s while dragging opens it; a line shows the drop place; the subtree
  moves along; never into itself. A target with content of its own gets that content as its first child. Ids stay, so `openPage` and links keep working.
- Columns, per tab or container: fixed number, or dynamic (least width, most columns, thresholds). A switch chooses what is dragged: containers, or single elements inside one.
- Styles: for one element, all alike, or the variables of `:root`; plus free CSS. Live preview.
- Risk: pages redraw themselves, so the layout is applied again after each redraw (`namesOf` in `cardtabs.js`); elements with no stable name need one.
- Order: tabs, columns, single elements, styles; each checked on every page with a real browser.
