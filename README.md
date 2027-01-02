# paper_cut

A local web app for reading research papers faster. It maps a paper, rewrites each section
in clear language, and lets you ask questions before you move on. Every rewritten paragraph
links back to the passage it came from.

It runs on your own computer, with a free model that runs there too, or with a paid
model from Claude, OpenAI or Gemini.

![The clear version of a section in the middle, with its source highlighted in the original on the right](docs/guide/source.png)

*The screenshots show "Attention Is All You Need" (Vaswani et al., 2017,
[arXiv:1706.03762](https://arxiv.org/abs/1706.03762)), with the authors' names blurred, read with
the free model Inkling 2 Mini.*

## What it does

- **Maps the paper:** the problem, the main claim, and a one-line summary of each section,
  marked *core*, *supporting* or *skim*.
- **Rewrites one section at a time** at the same level of detail, with rendered math.
  Background the model adds is labelled "Not from the paper".
- **Shows the original beside it:** click the page number after a paragraph to highlight
  its source.
- **Flags omissions:** passages the rewrite did not cite are listed under "Not covered".
- **Answers questions** about the section, using the whole paper, and says when the paper
  does not answer.
- **Remembers everything:** rewrites, questions and progress are saved on your computer.

## Install

You need [git](https://git-scm.com/downloads). On a Mac, the first use of `git` may offer to install
Apple's developer tools: accept, wait for it to finish, and start again.

**1. Get paper_cut and install it.**

*Mac:* open Terminal (press Cmd+Space, type "Terminal", press Enter), paste these lines and press
Enter. *Linux:* the same, in a terminal.

```bash
git clone https://github.com/raheem-dev/paper_cut.git
cd paper_cut
sh install.sh
```

*Windows:* open PowerShell from the Start menu, paste these lines and press Enter.

```powershell
git clone https://github.com/raheem-dev/paper_cut.git
cd paper_cut
powershell -ExecutionPolicy ByPass -File install.ps1
```

It also installs [uv](https://docs.astral.sh/uv/), if you do not have it. You need no administrator
rights for paper_cut or uv. The welcome page then opens in your browser. The first start can take a
minute.

**2. Choose a model.** Either:

- **Download** a free model. It runs on your computer. The download is needed once, and can take
  from a few minutes to an hour. Models marked "slow on this computer" take longer to answer.
- Or, if you have an API key from Anthropic (Claude), OpenAI or Google (Gemini), choose one of the
  company's models, paste the key and press **Start**. You pay the company for each use.

**3. Add a paper.** Drop a PDF on the start page. See the [User guide](#user-guide).

### Open, update or remove it

**To close it,** press **Quit** on the start page. This also frees the memory the model uses.

**To open it again,** use its icon:

| System | Where the icon is |
|---|---|
| Mac | Press Cmd+Space, type "paper_cut" and press Enter. It is in Applications in your home folder |
| Windows | On the desktop and in the Start menu |
| Linux | In the applications menu |

**To update it,** open the `paper_cut` folder from step 1 in a terminal, run `git pull`, then run the
installer again (the last line of step 1). Your papers and models are kept.

**To remove it,** quit it first. On a Mac, paste these lines in Terminal. **The second line also
deletes your papers and the downloaded models.**

```bash
uv tool uninstall paper-cut
rm -rf ~/.paper_cut ~/Applications/paper_cut.app
```

On Windows and Linux, run `uv tool uninstall paper-cut`, then delete the icon and the `.paper_cut`
folder in your home folder. You can also delete the `paper_cut` folder from step 1. A saved API key stays in your computer's password store until you delete
it there: look for an entry named `keys`, such as `anthropic_api_key`.

### Which computers it runs on

| System | Free models | Paid models |
|---|---|---|
| Mac with Apple Silicon | Tested | Expected to work, not tested yet |
| Linux | Expected to work, not tested yet | OpenAI tested with an earlier version, before the installer |
| Windows 10 or 11 | Expected to work, not tested yet | Expected to work, not tested yet |
| Intel Mac | No | Expected to work, not tested yet |

Free models are much faster with a graphics card that has its own memory (NVIDIA or AMD), or on
Apple Silicon.

It needs a recent browser: Chrome or Edge 123, Firefox 120, Safari 17.5, or later.

## User guide

### 1. Choose a model

The first time it opens, paper_cut shows **Welcome to paper_cut** and asks you to choose the model
that explains your papers. Later, press **Models** at the top of the page to see the same choices.
The line under the title shows the computer's memory and graphics card, which decide which free
models fit.

![The Models page: the free models that fit this computer, with their scores, sizes and a Download button for each](docs/guide/models.png)

- **Free models** run on your computer, and your papers stay there. Models with a score from the
  Artificial Analysis leaderboard come first, higher is better. "slow on this computer" means the
  model needs more memory than the graphics card has, so part of it runs on the processor. Press
  **Download** to get one, or **Start** for one you already have. The bar shows the download and
  the time left. **Cancel** stops it, and the next **Download** continues where it stopped.
- **Paid models** need an API key from Anthropic (Claude), OpenAI or Google (Gemini). Choose the
  model, paste the key and press **Start**. The key is checked with a free call, then saved in the
  computer's password store. Prices are in US dollars per million tokens, read / written. Use
  **Get a key** to open the company's key page.

![The paid models: Claude, OpenAI and Gemini, each with a model menu, a key field and a Start button](docs/guide/models-paid.png)

With a free (unpaid) Gemini key, Google may use your papers to improve its products. Do not use
one for unpublished papers.

### 2. Add a paper

The start page, **Read a paper**, says which model reads the paper and whether it leaves your
computer. Drop a PDF on the box, or click it to choose a file. Your earlier papers are listed below
it, with how many sections you have read. Click one to go back to where you stopped.

![The start page: a box to drop a PDF on, and the list of your papers with the sections read](docs/guide/library.png)

paper_cut first maps the paper: it finds the problem, the main claim, the sections and the terms
the paper uses. This takes a minute or two with a paid model, and can take longer with a free one.
It happens once per paper.

### 3. Read a section

A mapped paper opens on three panes: the sections on the left, the clear version of the current
section in the middle, and the original pages on the right.

![The reading screen: the section list, the rewritten Abstract in the middle, and the original first page on the right](docs/guide/reading.png)

- **The section list** gives a one-line summary of each section and how much it matters:
  *core*, *supporting* or *skim*. Click a section to open it. Read sections are marked "✓ read".
- **About this paper**, at the top of the list, holds the problem and the main claim. It is open
  until you finish your first section; click it to open it again.

  ![About this paper: the paper's problem and main claim](docs/guide/about.png)

- **The clear version** is written section by section, at the same level of detail as the paper,
  with the math rendered. "Written by" names the model. Anything the model adds that is not in the
  paper is marked "Not from the paper".

### 4. Check the source

Each paragraph ends with the page it came from, such as **p. 1**. Click it to scroll the original
to that passage and highlight it.

![A page number clicked in the rewrite, with the Abstract highlighted in the original page](docs/guide/source.png)

### 5. Look at "Not covered"

If the rewrite did not cite some passages of the section, a **Not covered** box appears under it.
Open it to see those passages, each with its page number, and read them in the original: the
rewrite may have left them out. "Some links are missing" means the rewrite cited passages that do
not exist.

### 6. Ask questions

The **Questions** box under the rewrite answers questions about the section, using the whole paper.
Press Enter to send, or Shift+Enter for a new line. Answers cite their pages like the rewrite, say when the paper does not
answer the question, and mark what the model adds as "Not from the paper". Questions and answers
are saved with the section.

![A question about what BLEU measures, with an answer that says the paper never defines it and cites the pages it uses](docs/guide/questions.png)

### 7. Move on

Press **Done, next: …** under the rewrite. The section is marked read, and the next one opens. It
is usually ready already, because paper_cut prepares the next section while you read. On the last
section the button says **Done, finish paper** and takes you back to the start page.

![The Abstract marked read in the section list, and the Introduction open](docs/guide/progress.png)

**Rewrite again** writes a new version of the section. With a paid model, this is a new paid call.

### 8. Glossary and original pages

- **Glossary**, at the top of the page, lists the paper's terms and symbols. Type in the box to
  filter them. Press **Close** or Esc to go back.

  ![The glossary filtered by "attention", with each term and its meaning](docs/guide/glossary.png)

- **Original** hides or shows the original pages, so the clear version can use the whole width.
  In a narrow window the original pages start hidden, and open over the text.

  ![The reading screen with the original pages hidden](docs/guide/no-original.png)

### 9. Cost, tokens and the model menu

The top of the page shows what the open paper has cost so far and how many tokens it used, for
example "Cost: $0.00 · Tokens: 73k". Free models cost nothing; for paid models the cost is an
estimate (see [Cost](#cost)). When more than one model is ready, a menu at the top switches between
them, and shows when a model is loading or downloading.

### 10. Stop paper_cut

Press **paper_cut** at the top left to go back to the start page, then press **Quit**. This stops
the app and frees the memory the model uses. Your papers, rewrites, questions and progress are
saved. Open it again with its icon (see [Open, update or remove it](#open-update-or-remove-it)).

![The page shown after Quit: paper_cut has stopped, and your papers are saved](docs/guide/stopped.png)

If something goes wrong, the page shows the error with a **Try again** button. See also
[Troubleshooting](#troubleshooting).

## Settings

Press **Models** at the top of the page to change the model or an API key. To use a model that is
not listed there, see [Add a model](#add-a-model). The rest is optional and for people who use a
terminal. An installed copy keeps everything in `~/.paper_cut`; a copy run
from the source code keeps its papers and `config.json` in the project folder. A command-line option
wins over an environment variable, which wins over the config file.

| Setting | Default | Meaning |
|---|---|---|
| `--config` | `~/.paper_cut/config.json`, or `config.json` in the project folder | The config file |
| `--use` | the model chosen last in the menu, else `use` | The model to start with: a name from the config, a built-in paid model or a downloaded free model |
| `app.port` or `--port` | `8321` | The port of the page |
| `app.data`, `PAPER_CUT_DATA` or `--data` | `data/` beside the config file | Where papers are saved |
| `PAPER_CUT_HOME` | `~/.paper_cut` | Where llama.cpp, the models and an installed copy's papers are kept |
| `--open` | | Also open the page in the browser |
| `ANTHROPIC_API_KEY`, `OPENAI_API_KEY`, `GEMINI_API_KEY` | | A company's key, instead of the one saved from the page |
| `PAPER_CUT_MODEL` | | The model to start with, only when there is no config file: a built-in paid model, or any other name, which is taken as an OpenAI model |

## Free models

A free model runs on your computer with [llama.cpp](https://github.com/ggml-org/llama.cpp)'s
`llama-server`. paper_cut downloads both, checks that they arrived whole, and starts and stops the
server itself. Your papers are not sent anywhere.

The **Models** page lists up to ten that should fit your computer, from the
[Artificial Analysis leaderboard](https://artificialanalysis.ai/leaderboards/models?weights=open):
first those with a score, then the most downloaded ones. They were not tested with paper_cut, and
the fit is an estimate. The list is looked up once a day, so the first start needs the internet.

A model already in Hugging Face's cache is not downloaded again.

Change the model with the menu. Only one local model runs at a time, so changing it restarts
llama-server, which takes from a few seconds to a minute. Choosing a paid model stops
llama-server, to free its memory. The model can't be changed while a rewrite or an answer is
being written. The choice is saved and used on the next start.
Each rewrite says which model wrote it, so "Rewrite again" with another model compares the two.

**What is different with a free model:**

- It gets the text extracted from the PDF, not the PDF itself, because llama-server does not
  read PDFs. Equations, tables and the text in figures are often garbled in that text, so
  explanations of them are weaker than with a paid model. The model is told to say when it cannot read
  something.
- It is slower. Reading a paper the first time can take a minute or more; later calls about
  the same paper reuse that work.
- It answers one call at a time. A question waits while the next section is being prepared.

## Paid models

Choose one on the **Models** page and paste the company's API key. The key is checked with a free
call and kept in your computer's password store. The menu at the top lists the paid models of each
company whose key you entered.

| Company | Models |
|---|---|
| Claude (Anthropic) | `claude-opus-5-6`, `claude-sonnet-5-6`, `claude-haiku-5-5`, `claude-fable-5-2`, `claude-opus-5-5` |
| OpenAI | `gpt-6.2-sol`, `gpt-6.3-astra`, `gpt-6.2-astra`, `gpt-6.1-terra`, `gpt-6-luna` |
| Gemini (Google) | `gemini-helium`, `gemini-4-carbon`, `gemini-4-neon`, `gemini-3.8-flash`, `gemini-3.5-flash-lite` |

Claude and Gemini were not tested with a real paper yet. Claude takes PDFs of up to 23 MB.

### The config file

You do not need one: the Models page works without it. To make one, copy `config.example.json` to
`~/.paper_cut/config.json` for an installed copy, or to `config.json` in the project folder. The app
reads it at startup.

#### Add a model

The Models page lists the built-in models only. To use another one, add it to the config file:

1. Quit paper_cut.
2. Open the config file (`~/.paper_cut/config.json` for an installed copy, `config.json` in the
   project folder otherwise), or create it from `config.example.json`.
3. Add the model to `models`, written as an object, as in the examples below.
4. Start paper_cut again with its icon, and choose the model in the menu at the top of the page.

**A newer paid model from Claude, OpenAI or Gemini:**

```json
{
  "models": {
    "gpt-6.2-sol": {},
    "gpt-6.1-sol": {"provider": "openai", "label": "GPT-6.1 Sol", "model": "gpt-6.1-sol",
                    "prices": {"input": 2.00, "cached": 0.10, "cache_write": 2.50, "output": 10.00}}
  }
}
```

- `model` is the model's ID in the company's API documentation, here `gpt-6.1-sol` from OpenAI's
  [models page](https://developers.openai.com/api/docs/models/gpt-6.1-sol). `prices` are US
  dollars per million tokens, from the company's
  [price page](https://developers.openai.com/api/docs/pricing) (standard rate, December 2026).
  Without them, the cost shows as unknown.
- The name before the settings (`"gpt-6.1-sol"`) is the model's name in the config, which `use`
  and `--use` refer to. It can be any name. `label` is the text shown in the menu.
- It uses the company's key, which all its models share. Enter it once on the Models page (choose
  any of the company's models and press **Start**), or set `ANTHROPIC_API_KEY`, `OPENAI_API_KEY`
  or `GEMINI_API_KEY`.

**A free model from Hugging Face:**

```json
{
  "models": {
    "my-model": {"provider": "llamacpp", "label": "My model",
                 "hf": "<user>/<repo>-GGUF:Q4_K_M", "context": 32768}
  }
}
```

- `hf` is a repo that holds GGUF files, then `:` and the quant from a file name, such as `Q4_K_M`.
  It is downloaded at the next start, into Hugging Face's cache. Or give `file` with the full path
  of a `.gguf` file you already have.
- `context` must hold the paper's text plus the answer. For scale, the 15-page "Attention Is All
  You Need" is about 12,400 tokens. 32768 suits most papers; raise it for long ones if there is
  memory.

**What to expect:**

- Added models are in the menu at the top of the page, not on the Models page.
- With a config file, paper_cut starts the first model (or `use`) at once, without the welcome page.
- The built-in paid models of each company whose key you saved, and the free models you downloaded,
  stay in the menu.
- If paper_cut does not open, the message names the file and the setting to fix. It is in the
  terminal, or in `~/.paper_cut/paper_cut.log` when paper_cut starts from its icon.

Models of other companies, and OpenAI-compatible servers such as OpenRouter, Groq, Ollama or LM
Studio, cannot be added yet.

#### The config file's fields

The short form lists built-in models by name, and they are always in the menu. The first one is
used at the first start:

```json
{"models": ["gpt-oss-20b", "gemma-4-26b", "gpt-6.2-sol"]}
```

The menu also shows the paid models of each company whose key you entered, and the free models you
downloaded.

| Built-in model | Settings |
|---|---|
| `gemma-4-e4b` | Gemma 4 E4B: `unsloth/gemma-4-E4B-it-GGUF:Q4_K_M`, `context` 65536 |
| `gpt-oss-20b` | gpt-oss 20B: `ggml-org/gpt-oss-20b-GGUF`, `context` 65536, `reasoning_effort` medium |
| `gemma-4-12b` | Gemma 4 12B: `unsloth/gemma-4-12b-it-GGUF:Q4_K_M`, `context` 65536 |
| `gemma-4-26b` | Gemma 4 26B: `unsloth/gemma-4-26B-A4B-it-GGUF:UD-Q4_K_M`, `context` 65536 |
| The paid models above | They need an API key |

The local models also set `temperature` 1.0 and `max_output_tokens` 16384. Two were tried on a
42-page paper on a Mac with 24 GB of memory. Gemma 4 E4B linked its text back to the paper most
reliably. gpt-oss 20B gave more detail on the maths, but one of its three rewrites had no links.

To change a setting or add a model, write `models` as an object. A built-in model needs only the
settings that differ; any other model needs `provider` and its own settings:

```json
{
  "models": {
    "gpt-oss-20b": {},
    "gemma-4-26b": {"context": 16384},
    "my-model": {"provider": "llamacpp", "file": "~/models/my-model.gguf", "context": 32768}
  }
}
```

Every field is optional except `models`, and the fields each model needs (below). A misspelt or
unknown field is reported, not ignored:

| Field | Meaning |
|---|---|
| `app.port`, `app.data` | The page's port, and where papers are saved (relative to the config file) |
| `use` | The model to start with, unless one was chosen in the menu before. It must be one of `models`. Default: the first model |
| `llama_server.command` | Your own llama-server program, instead of the one paper_cut downloads; a list such as `["llama", "serve"]` also works |
| `llama_server.port` | llama-server's port (8080), which must differ from `app.port`. If it is busy, a free one is used. It listens on this computer only |
| `models` | The models of the menu, by name. Names may hold letters, digits, `_`, `.` and `-` |

Every model needs `provider` (`anthropic`, `openai`, `gemini` or `llamacpp`); a built-in model has
it already. Any model may have `label` (the menu text), `timeout` (seconds; 600 for paid models,
1800 for local ones), `temperature` (0 to 2; not for Claude) and `max_output_tokens`. Generation
settings are sent only when they are set.

| Paid model field | Meaning |
|---|---|
| `model` | The API model. Required |
| `prices` | USD per 1M tokens: `input`, `cached`, `output`, and `cache_write` (defaults to `input`). Known for the built-in models; for another model without it, the cost is shown as unknown. `long_after` and `long_times` raise all prices for calls with more input tokens |

An API key never goes in the file; enter it on the **Models** page.

| `llamacpp` field | Meaning |
|---|---|
| `hf` or `file` | One of them is required: a Hugging Face repo (`repo` or `repo:quant`), downloaded on first use, or the path of a `.gguf` file. Give the full path or one that starts with `~/`: a relative path is read from the folder the app was started in, which is not known when it starts from its icon |
| `context` | Required. The context size in tokens. It must hold the whole paper's text plus the answer. Larger needs more memory |
| `kv_cache` | `f16`, `q8_0` or `q4_0`: a smaller cache leaves room for a larger context |
| `reasoning_effort` | `low`, `medium` or `high`: how long gpt-oss thinks before it answers |
| `args` | More llama-server options, as a list such as `["--top-k", "64"]`. `--host` and `--port` are refused |

paper_cut starts llama-server with `-m <file>` or `-hf <repo>`, then `--jinja -c <context> -np 1 -fa on`,
`-ctk` and `-ctv` when `kv_cache` is set, your `args`, and last `--host 127.0.0.1 --port <port>`.
llama-server's output, with the full command line at the top of each start, is in
`data/llama-server.log`. If the app stops with a message about the
config, it names the file and the setting to fix.

To change how rewrites and answers read, edit `paper_cut/prompts.py`. The prompts are written
for a reader who knows machine learning, computer vision and robotics.

## Cost

Local models cost nothing. You pay the company for each call to its model. The top of the page shows
the cost and the tokens of the open paper so far. The cost is an estimate from the list prices of
2026-12-29, and does not include discounts, taxes or later price changes.

Measured on one 10-page paper with `gpt-6.2-sol` in December 2026:

| Step | Cost |
|---|---|
| First call on a paper, which also stores it in OpenAI's cache | about $0.21 |
| Each later rewrite or answer while the cache is warm | about $0.01 to $0.04 |
| The whole paper, read in one sitting (estimate) | about $0.50 to $0.70 |

- The cache lasts 30 minutes with OpenAI and an hour with Claude; Gemini does not promise a time. Coming back after a longer break costs the first-call price again.
- The next section is rewritten ahead of time. You pay for it even if you never open it.
- Reopening saved rewrites and answers is free. So is "Try again" after a lost connection, if the
  rewrite finished in the meantime.
- "Rewrite again" always writes a new rewrite and is paid.
- A paper is mapped once. Its map is never replaced.

## Your data

Each paper has its own folder, `data/<paper id>/`:

| File | Contents |
|---|---|
| `paper.pdf` | The uploaded file |
| `blocks.json` | Its text blocks and page sizes |
| `state.json` | Title, reading progress and token use |
| `map.json` | Sections and glossary |
| `rewrites/` | The clear version of each section |
| `chats/` | Your questions and the answers, per section |

`data/settings.json` holds the model chosen last in the menu, and `data/llama-server.log` the
output of llama-server. To remove a paper, stop the app and delete its folder. To move your
papers to another computer, copy the `data` folder.

## Privacy

- With a paid model, the whole PDF is sent to that company with every call. Do not use it for papers
  you may not share; use a local model instead, which sends nothing over the network.
- With a free (unpaid) Gemini key, Google may use what you send to improve its products, and people
  may read it. This does not apply in the EEA, Switzerland and the UK.
- OpenAI and Gemini calls use `store=False`, which asks them not to keep the response. It is not a
  zero-retention guarantee.
- To list the free models, the app asks artificialanalysis.ai and huggingface.co for public pages.
  Nothing about you or your papers is sent.
- Everything else stays on your computer. The server only accepts connections from the same
  computer, and refuses requests from other websites.

## How it works

1. `pdf.py` splits the PDF into numbered text blocks (`b1`, `b2`, ...) in reading order.
2. The model maps the paper. `sections.py` turns the map into a range of blocks per section.
3. The model rewrites one section at a time and cites blocks, like `[[b12,b13]]`. The page
   turns the citations into links.
4. `sections.py` lists the blocks the rewrite did not cite. This catches omissions. It cannot
   tell whether an explanation is wrong, so check the original when something matters.

Every call sends the same content first (instructions, PDF, blocks) and the task last, so
the company's prompt cache covers the paper. A local model gets the same start without the PDF, and
llama-server reuses it in the same way.

| File | Role |
|---|---|
| `paper_cut/app.py` | The web server and its routes |
| `paper_cut/pdf.py` | PDF to numbered blocks; page images |
| `paper_cut/config.py` | The config file: models, ports and the data folder |
| `paper_cut/catalog.py` | Model files the app downloads itself |
| `paper_cut/leaderboard.py` | The free models that fit, from the leaderboard |
| `paper_cut/hardware.py` | Looks at the computer: memory, graphics card and disk |
| `paper_cut/downloads.py` | Downloads llama.cpp and the models |
| `paper_cut/setup.py` | The paid models of the Models page, and saving API keys |
| `paper_cut/icon.py` | Adds the icon |
| `install.sh`, `install.ps1` | The installers |
| `paper_cut/llm.py` | The model calls (Claude, OpenAI, Gemini and local), key lookup and cost estimate |
| `paper_cut/local_server.py` | Starts and stops llama-server |
| `paper_cut/models.py` | The models of the menu, and switching between them |
| `paper_cut/prompts.py` | All prompt text |
| `paper_cut/sections.py` | Section ranges, citations and the "Not covered" check |
| `paper_cut/store.py` | Saved files under `data/` |
| `paper_cut/jobs.py` | Background model calls that survive a closed tab |
| `paper_cut/static/` | The page: `index.html`, `app.js`, `style.css`, and bundled libraries in `vendor/` |
| `tests/` | Tests that run without any API key |
| `docs/guide/` | The README's screenshots |

## Limits

- Scanned PDFs are refused, because they have no text.
- Reading order assumes one or two columns.
- PDFs larger than 35 MB are refused.
- Words hyphenated at a line end are joined, so a real hyphen there is lost
  ("self-attention" can become "selfattention" in the extracted text).
- Tested on a small number of computer vision papers.

## Troubleshooting

| Problem | Fix |
|---|---|
| "No ... key found" | Press **Models** at the top of the page and paste the company's key |
| "... rejected the API key" | Press **Models** and paste a valid key |
| The page is blank or unstyled | Update the browser to a version listed under Install |
| The port is already in use | Start with another port: `uv run paper-cut --port 8400` |
| Tests fail to start on a machine with ROS | Run `env -u PYTHONPATH uv run pytest` |
| The menu says that llama-server "was not found" | Correct `llama_server.command` in the config, or remove it |
| The icon does nothing | Look in `~/.paper_cut/paper_cut.log` |
| A model I added is not on the Models page | Added models are in the menu at the top of the page. See [Add a model](#add-a-model) |
| A download stops | Press the button again. It continues where it left off |
| "The paper does not fit in the model's context" | Raise `context` for the model; use `"kv_cache": "q8_0"` to save memory |
| A local model fails to load or the Mac slows down | The model needs more memory than is free. Close other apps, lower `context`, or pick a smaller `hf` quant |

## Licence

paper_cut is free software under the [MIT License](LICENSE). It reads PDFs with
[pdfplumber](https://github.com/jsvine/pdfplumber) and [pdfminer.six](https://github.com/pdfminer/pdfminer.six)
(MIT), and draws their pages with [pypdfium2](https://github.com/pypdfium2-team/pypdfium2)
(Apache-2.0 or BSD-3-Clause), which includes Google's PDFium (BSD-3-Clause).

The bundled browser libraries keep their own licences; see
[paper_cut/static/vendor/README.md](paper_cut/static/vendor/README.md).

## Running it from the source code

```bash
git clone https://github.com/raheem-dev/paper_cut.git
cd paper_cut
uv run paper-cut
```

Then open <http://127.0.0.1:8321>. Stop it with Ctrl+C. [uv](https://docs.astral.sh/uv/) installs
Python and the packages.

## Tests

```bash
uv run pytest
```

The tests use a fake model and a fake llama-server, so they need no key, no llama.cpp and cost
nothing.
