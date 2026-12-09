# Braze Canvas scan: how it works

## Overview

```mermaid
flowchart TD
    A([Start]) --> B["Enable truststore<br/>(Windows cert store, for the proxy)"]
    B --> C["Load config<br/>endpoint, API key, period, costs"]
    C --> D["GET /canvas/list?page=N"]
    D --> E{"Page has<br/>100 canvases?"}
    E -- yes --> F["N = N + 1"] --> D
    E -- no --> G["Full list of canvases"]

    G --> H{"Next canvas?"}
    H -- yes --> I["GET /canvas/data_summary<br/>canvas_id, starting_at, ending_at,<br/>include_step_breakdown=true"]
    I --> J{"Request OK?"}
    J -- "429" --> K["Wait 2^attempt s"] --> I
    J -- error --> L["Add to errors list"] --> H
    J -- ok --> M["Sum 'sent' per channel<br/>across every step<br/>(in-app: 'impressions')"]
    M --> N["cost = Σ qty × COST_PER_CHANNEL<br/>(fallback DEFAULT_COST)"]
    N --> O["Add to results list"] --> H

    H -- no --> P["Sort results by cost"]
    P --> Q["Print totals + top 10"]
    Q --> R[("canvas_costs.csv")]
    R --> S([End])
```

## Sequence of API calls

```mermaid
sequenceDiagram
    autonumber
    participant NB as Notebook
    participant PX as Corporate proxy
    participant BR as Braze REST API

    NB->>PX: GET /canvas/list?page=0
    PX->>BR: forward (TLS inspected, trusted via truststore)
    BR-->>NB: canvases[] (up to 100)
    Note over NB,BR: repeat with page=1, 2, ... until a page has fewer than 100

    loop for each canvas
        NB->>PX: GET /canvas/data_summary?canvas_id=...
        PX->>BR: forward
        BR-->>NB: data.step_stats.{step}.messages.{channel}[].sent
        NB->>NB: sum per channel, multiply by cost
    end

    NB->>NB: totals + canvas_costs.csv
```

## Where the numbers come from

```mermaid
flowchart LR
    R["data_summary response"] --> S["data.step_stats"]
    S --> S1["step A"]
    S --> S2["step B"]
    S1 --> M1["messages.email[].sent"]
    S1 --> M2["messages.sms[].sent"]
    S2 --> M3["messages.ios_push[].sent"]
    M1 & M2 & M3 --> T["messages_per_channel<br/>{email: n, sms: n, ios_push: n}"]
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
