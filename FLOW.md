# Braze Canvas scan: how it works

## Files

| File | Role |
|---|---|
| `scan_canvas.ipynb` | Sandbox and **source of truth**. `# [script]` cells hold the definitions; `# [sandbox]` cells try them. |
| `export_script.py` | Copies the `[script]` cells to `scan_canvas.py` and adds the `__main__` guard. |
| `scan_canvas.py` | Generated script: `python scan_canvas.py --start 2026-11-01 --end 2026-11-30`. Don't edit by hand. |
| `app.py` | Local web app (Streamlit) on top of `scan_canvas.py`: period form, costs per channel, chart, table, CSV. Interface only. |
| `run_app.bat` | Double-click launcher: creates `.venv`, installs the requirements on first use, opens the app. |
| `postman/` | OpenAPI spec of the Braze endpoints used, and a local mock (`node postman/mocks/braze-canvas/default.js`, port 4010). |

## Overview

`/canvas/data_summary` only accepts ranges of **more than 0 and less than 14 days**
(otherwise `400 series range must be greater than 0 and less than 14`), so the period is split
into windows of at most `MAX_WINDOW_DAYS` (13) days and the windows are added together.

```mermaid
flowchart TD
    A([Start]) --> B["Enable truststore<br/>(Windows cert store, for the proxy)"]
    B --> C["load_credentials()<br/>endpoint + API key from .env"]
    C --> D["list_canvases(): GET /canvas/list?page=N"]
    D --> E{"Page has<br/>100 canvases?"}
    E -- yes --> F["N = N + 1"] --> D
    E -- no --> G["Full list of canvases"]

    G --> W["split_period(start, end)<br/>windows of at most 13 days"]
    W --> H{"Next canvas?"}
    H -- yes --> V{"Next window?"}
    V -- yes --> I["GET /canvas/data_summary<br/>canvas_id, window start/end,<br/>include_step_breakdown=true"]
    I --> J{"Request OK?"}
    J -- "429" --> K["Wait 2^attempt s"] --> I
    J -- error --> L["Add canvas to errors"] --> H
    J -- ok --> M["count_messages(): sum 'sent'<br/>per channel across every step<br/>(in-app: 'impressions')"]
    M --> X["Add to the canvas's<br/>per-channel totals"] --> V
    V -- no --> N["compute_cost() = Σ qty × COST_PER_CHANNEL<br/>(fallback DEFAULT_COST)"]
    N --> O["Add to results"] --> H

    H -- no --> P["Sort results by cost"]
    P --> Q["print_report(): totals + top 10"]
    Q --> R[("write_csv(): canvas_costs.csv")]
    R --> S([End])
```

## Sequence of API calls

```mermaid
sequenceDiagram
    autonumber
    participant NB as Notebook / script
    participant PX as Corporate proxy
    participant BR as Braze REST API

    NB->>PX: GET /canvas/list?page=0
    PX->>BR: forward (TLS inspected, trusted via truststore)
    BR-->>NB: canvases[] (up to 100)
    Note over NB,BR: repeat with page=1, 2, ... until a page has fewer than 100

    loop for each canvas
        loop for each window (< 14 days)
            NB->>PX: GET /canvas/data_summary?canvas_id=...&starting_at=...&ending_at=...
            PX->>BR: forward
            BR-->>NB: data.step_stats.{step}.messages.{channel}[].sent
            NB->>NB: add to the canvas's per-channel totals
        end
        NB->>NB: multiply by cost
    end

    NB->>NB: totals + canvas_costs.csv
```

## Where the numbers come from

```mermaid
flowchart LR
    R["data_summary response<br/>(one per window)"] --> S["data.step_stats"]
    S --> S1["step A"]
    S --> S2["step B"]
    S1 --> M1["messages.email[].sent"]
    S1 --> M2["messages.sms[].sent"]
    S2 --> M3["messages.ios_push[].sent"]
    M1 & M2 & M3 --> T["messages_per_channel<br/>{email: n, sms: n, ios_push: n}<br/>summed over every window"]
    T --> C["cost per canvas"]
    C --> G["total cost over all canvases"]
```

## Rendering this file

The diagrams use [Mermaid](https://mermaid.js.org/). Pick one option:

- **GitHub / GitLab / Azure DevOps**: rendered natively, nothing to install.
- **VS Code**: install the extension *Markdown Preview Mermaid Support* (`bierner.markdown-mermaid`) and open the preview (`Ctrl+Shift+V`).
- **Export to SVG/PNG/PDF** with the Mermaid CLI (requires Node.js):

  ```bash
  npm install -g @mermaid-js/mermaid-cli
  mmdc -i FLOW.md -o FLOW-rendered.md   # replaces each diagram with an SVG
  mmdc -i FLOW.md -o flow.pdf
  ```
