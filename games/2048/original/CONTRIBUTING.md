# Contributing

Create a branch from `master` for changes, then open a pull request into `master`.
Keep changes focused and use two-space indentation in JavaScript.

This fork runs directly in modern browsers. Edit `style/main.css`; the obsolete
SCSS/AppCache build path has been removed because it did not contain the current UI.

Run `node --test tests/*.test.js` before submitting. For UI changes, also check
light/dark themes, 3×3/4×4/5×5 boards, touch and keyboard controls, narrow screens,
resizing, dialogs, saved-game reloads and offline startup in a browser.
Keep test profiles, screenshots and exported player data outside the repository.

For releases, update the visible version and current announcement in `index.html`,
move the previous announcement into history, and update the matching asset version
and cache name in `js/bootstrap.js` and `sw.js`.
