# Architecture Diagrams

Editable Mermaid sources for the implemented 6-stage DPDP Act 2023 policy analysis backend:

- `architecture.mmd`: End-to-end runtime pipeline (Stages 1–3, 5–6), offline Gazette statutory tree builder (Stage 4), Kev `/v1/systemone` sidecar, and SQLite WAL store.
- `uml-model.mmd`: Core Pydantic domain models, `StatuteTree` AST, many-to-many links, `ReportRollup`, and the `DecisionClient` protocol.

## Regenerating PNG & SVG exports

Requires `@mermaid-js/mermaid-cli` (`mmdc`):

```bash
mmdc -i docs/diagrams/architecture.mmd -o docs/diagrams/architecture.svg -c docs/diagrams/mermaid-config.json
mmdc -i docs/diagrams/architecture.mmd -o docs/diagrams/architecture.png -c docs/diagrams/mermaid-config.json -s 2
mmdc -i docs/diagrams/uml-model.mmd -o docs/diagrams/uml-model.svg -c docs/diagrams/mermaid-config.json
mmdc -i docs/diagrams/uml-model.mmd -o docs/diagrams/uml-model.png -c docs/diagrams/mermaid-config.json -s 2
```
