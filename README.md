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

## How the trace works

- **JSON → XML** is exact. Each criterion's `clause_id` ends in `<GQID>=<choice>`, which identifies a `<Question>`, its `<QuestionDef>` and a `<Choice>`. Notes match by `NoteCID`; outcomes match by `GRID`.
- **Logic gates** (AND / OR / NONE) have no citation of their own. They're verified by the path check, which enumerates every answer combination the XML allows (respecting choose-one, choose-all and exclusive choices), follows the XML `<Action>` / `<Condition>` routing, evaluates the JSON tree with the same answers, and compares the approved codes.
- **PDF → XML** uses the GQID headings and the `n:` choice numbers in the PDF text, so it needs PDFs laid out like the InterQual XML view export.

## Code

- `policy_viewer/engine.py`: parsing, anchors, checks and path simulation. No UI.
- `policy_viewer/views.py`: HTML for the panes and the inspector.
- `policy_viewer/app.py`: the NiceGUI app.
- `policy_viewer/static/`: styles and the click-to-highlight script.
- `tests/test_engine.py`: equivalence and mutation tests. Point them at real files:

```bash
POLICY_XML=policy.xml POLICY_JSON=policy.json uv run pytest -q
```

Policy files are never copied into this folder. Uploaded copies and rendered PDF pages live in a temporary folder.
