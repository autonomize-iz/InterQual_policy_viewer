# Policy Trace

An app for clinical reviewers to check that a Decide **JSON** policy matches the InterQual **XML** export it was built from, with the **PDF** rendering alongside as a reading aid.

Click any question, answer, rule or note in one view to highlight the same item in the other two.

## Run

```bash
uv run python -m policy_viewer --xml policy.xml --json policy.json --pdf policy.pdf
```

The app opens in your browser at http://localhost:8710. The PDF is optional. If you leave out the file arguments, use **Open files** in the app to choose them.

Options: `--port 8720`, `--host 127.0.0.1`, `--no-browser`, `--native` (opens a desktop window; needs `uv add pywebview`).

## Shared Azure Virtual Desktop (no server needed)

Colleagues run their own copy on a shared AVD, straight from a shared drive.

**One-time setup (owner)**

1. Put this repository on the shared drive, for example `S:\PolicyTrace` (a `git clone`, or a copy). Colleagues only need read access.
2. Put `uv.exe` (Windows x64, from the official uv releases) in `S:\PolicyTrace\tools\`.
3. Tell colleagues to double-click `S:\PolicyTrace\scripts\windows\Start-PolicyTrace.cmd`.

**What happens when a colleague runs it**

- The first run sets up Python and the packages in their own profile (`%LOCALAPPDATA%\PolicyTrace`) and takes a minute or two. Later runs start in seconds. Nothing is written to the shared drive.
- The app picks a free port, so several people can use it on the same desktop at once, and opens in their browser.
- Closing the black window stops it.

To update everyone, update the folder on the shared drive (`git pull`). Each person's setup refreshes on their next start.

The first run downloads Python and packages from the internet. If the AVD has no internet access, run the launcher once on a machine that does and copy its `%LOCALAPPDATA%\PolicyTrace\python` and `uv-cache` folders into the same place on the AVD, or ask IT to allow `github.com`, `pypi.org` and `files.pythonhosted.org`.

On a multi-session desktop, everyone shares one `localhost`. A colleague on the same AVD could open your Policy Trace address if they knew its port. Use the hosted option below if reviewers must not see each other's open policies.

## Deploy (internal, Azure AD sign-in)

The hosted app signs reviewers in with Microsoft (Entra ID) and gives each person their own workspace: what one reviewer opens, nobody else sees. It runs as one Chainguard container behind its own nginx ingress, following the platform's standalone Helm profile.

| Piece | Where |
|---|---|
| Sign-in | `policy_viewer/auth.py`, turned on with `PV_AUTH=azure`. Every route except `/health` and the sign-in routes needs a session. The app refuses to listen beyond localhost without sign-in. |
| Image | `Dockerfile` (multi-stage Chainguard, non-root, port 8080). All dependencies are on PyPI. |
| Chart | `helmcharts/policy-trace/`: one replica, own ingress with TLS, `/tmp` scratch volume, read-only root filesystem. |
| Settings | `.env.example` lists every variable. `AZURE_AD_CLIENT_SECRET` and `SESSION_SECRET` are secrets. |

What each team provides:

- **IT (Entra ID)**: a single-tenant app registration with the redirect URI `https://<host>/auth/callback`, a client secret, and "Assignment required" on its enterprise application, with the reviewers (or a group) assigned.
- **DevOps**: an image repository and CI build, the ingress host and TLS, the Helm release in an environment, and the two secrets.

```bash
make docker-build && make docker-run      # local check with a filled-in .env
make helm-lint && make helm-template
```

Uploaded policies and rendered PDF pages stay in the pod's scratch space and disappear when it restarts. One replica only: each reviewer's open policy is held in memory, and NiceGUI keeps a live connection per tab.

## What you see

| Area | Shows |
|---|---|
| Header | Release, versions, and the overall verdict: does the JSON give the same result as the XML for every possible way of answering? |
| PDF | The rendered PDF. Every question, choice, rule and note is clickable. Use − / + to zoom. |
| JSON › Logic | The Decide logic as a tree: *All of*, *Any of*, *Not chosen*. Each criterion shows the GQID and choice it cites, and a status icon. |
| JSON › Checks | Policy-level checks: same subset and version, outcomes and codes, wording, notes, items missing from the PDF. |
| JSON › Coverage | Every XML answer choice: whether it's in the JSON, and if not, why (for example, it only leads to "criteria not met"). |
| JSON › Paths | Every possible path through the XML questions, run through both the XML routing and the JSON logic. Filter to *Disagree* to find mismatches. |
| XML | The source file with line numbers. Green dot = choice cited by the JSON, grey = choice that only leads to "not met". |
| Inspector (bottom) | Details for the selected item: XML lines, checks, PDF text, the JSON nodes that cite it, or the steps of a path. |

The menu on the left (collapse it with the arrow at the bottom) switches between **Trace** and **Pathways**.

### Pathways

The PDF on the left, and on the right a switcher between three views of the same policy:

| View | Built from | Shows |
|---|---|---|
| Walkthrough | XML | Pick a starting point, then answer one question at a time as the XML routes it, until you reach a decision. Each step shows the XML rule that fired. The decision says whether the JSON gives the same result for your answers. Click an earlier step to change it. |
| Tree | XML | Every route from each starting point to a decision. Each choose-one answer gets its own branch, so later questions repeat under every branch that reaches them. Choose-all questions branch once per XML rule. Each outcome shows whether the JSON agrees, and a tick once you have walked it. |
| Graph | JSON | The Decide logic with each node drawn once: a circle per criterion (coloured by GQID) and a box per AND / OR / NOT gate. Click a node to highlight everything under it and its text in the PDF. Drag to pan, scroll to zoom. |

**Starting points**: the first question whose answers lead different ways (for the loop-recorder policy, GQID 100, the request type) is the fork. Each of its answers is a starting point. Questions before it, such as age, are asked on every pathway.

## How the trace works

- **JSON → XML** is exact. Each criterion's `clause_id` ends in `<GQID>=<choice>`, which identifies a `<Question>`, its `<QuestionDef>` and a `<Choice>`. Notes match by `NoteCID`; outcomes match by `GRID`.
- **Logic gates** (AND / OR / NONE) have no citation of their own. They're verified by the path check, which enumerates every answer combination the XML allows (respecting choose-one, choose-all and exclusive choices), follows the XML `<Action>` / `<Condition>` routing, evaluates the JSON tree with the same answers, and compares the approved codes.
- **PDF → XML** uses the GQID headings and the `n:` choice numbers in the PDF text, so it needs PDFs laid out like the InterQual XML view export.

## Code

- `policy_viewer/engine.py`: parsing, anchors, checks and path simulation. No UI.
- `policy_viewer/views.py`: HTML for the panes and the inspector.
- `policy_viewer/pathways.py`: starting points and the tree from the XML routing, the layered graph from the JSON.
- `policy_viewer/app.py`: the NiceGUI app, with one workspace per signed-in reviewer.
- `policy_viewer/auth.py`: Azure AD sign-in for the hosted app.
- `policy_viewer/static/`: styles, the Trace page script (`app.js`) and the Pathways page script (`paths.js`).
- `scripts/windows/Start-PolicyTrace.cmd`: the shared-AVD launcher.
- `tests/`: sign-in, equivalence, mutation and pathway tests. The policy tests need real files:

```bash
POLICY_XML=policy.xml POLICY_JSON=policy.json uv run pytest -q
```

Policy files are never copied into this folder. Uploaded copies and rendered PDF pages live in a temporary folder.
