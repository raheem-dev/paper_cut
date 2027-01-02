# Bundled libraries

These files are copied unchanged from the official npm packages. They are bundled so the app
works offline.

| Library | Version | Files | Licence |
|---|---|---|---|
| [KaTeX](https://katex.org) | 0.19.1 | `katex.min.js`, `katex.min.css` | MIT, see `LICENSE-katex` |
| KaTeX fonts | 0.19.1 | `fonts/*.woff2` | SIL Open Font License 1.1, stated inside each font file |
| [marked](https://marked.js.org) | 18.4.2 | `marked.umd.js` | MIT, see `LICENSE-marked` |
| [DOMPurify](https://github.com/cure53/DOMPurify) | 3.5.1 | `purify.min.js` | Apache 2.0 or MPL 2.0, see `LICENSE-dompurify` |

To update one, run `npm pack <name>@<version>` and copy the same files from the package.
