# Policy Trace

A local app for clinical reviewers to check that a Decide **JSON** policy matches the InterQual **XML** export it was built from, with the **PDF** rendering alongside as a reading aid.

Click any question, answer, rule or note in one view to highlight the same item in the other two.

## Run

```bash
uv run python -m policy_viewer --xml policy.xml --json policy.json --pdf policy.pdf
```

The app opens in your browser at http://localhost:8710. The PDF is optional. If you leave out the file arguments, use **Open files** in the app to choose them.

Options: `--port 8720`, `--no-browser`, `--native` (opens a desktop window; needs `uv add pywebview`).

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
- `policy_viewer/app.py`: the NiceGUI app.
- `policy_viewer/static/`: styles, the Trace page script (`app.js`) and the Pathways page script (`paths.js`).
- `tests/`: equivalence, mutation and pathway tests. Point them at real files:

```bash
POLICY_XML=policy.xml POLICY_JSON=policy.json uv run pytest -q
```

Policy files are never copied into this folder. Uploaded copies and rendered PDF pages live in a temporary folder.
