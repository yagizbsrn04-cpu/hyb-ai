# Database

PostgreSQL 16 with pgvector. The schema is in `backend/hyb/models.py`; Alembic migrations are in `backend/migrations`.

```mermaid
erDiagram
  users ||--o{ sessions : has
  users ||--o{ providers : owns
  providers ||--o{ model_configs : offers
  users ||--o{ collections : owns
  collections |o--o{ files : groups
  users ||--o{ files : owns
  files ||--o{ segments : "extracted as"
  files ||--o{ chunks : "indexed as"
  users ||--o{ conversations : owns
  conversations ||--o{ messages : contains
  users ||--o{ agent_configs : adjusts
  users ||--o{ workflows : owns
  workflows |o--o{ tasks : "runs as"
  users ||--o{ tasks : owns
  tasks ||--o{ task_steps : contains
  tasks ||--o{ task_events : logs
  tasks |o--o{ files : creates
  users ||--o{ memories : owns
  users ||--o{ usage_records : causes
```

Also: `jobs` (queue), `rate_windows`, `audit_logs`, `system_settings`.

- Every table with user data has an indexed `owner_id`, or belongs to a row that has one. Deleting a user removes everything; audit entries stay without the name.
- `segments` hold extracted content in order. `chunks` hold overlapping pieces for search, with a generated keyword index and an optional vector. Vectors of different models can coexist; each is compared only with its own model.
- A partial unique index on `jobs` allows one live job per file or task, which makes queueing repeatable without duplicates.
- Workflow runs are `tasks` with `kind = 'workflow'`, so history, events and retry work the same.
- Roles are a checked column (`admin`, `user`). Attachments are file ids on a message. Separate tables for these would add joins without a use in this version.
