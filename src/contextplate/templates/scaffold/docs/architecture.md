# Architecture

<!-- One page max. Agents read this only when touching module boundaries, so make it a map, not a manual. -->

## Overview

<2 to 3 sentences: what the system does and its main moving parts.>

## Components

| Component  | Path            | Responsibility                    |
| ---------- | --------------- | --------------------------------- |
| <API>      | `src/api/`      | <handles HTTP, validation>        |
| <Core>     | `src/core/`     | <business logic, no I/O>          |
| <Adapters> | `src/adapters/` | <database, queues, external APIs> |

## Data flow

<request -> api -> core -> adapters -> response. Add a Mermaid diagram if it helps.>

## Invariants

- <Rules that must never break, e.g. "core/ never imports adapters/".>

## External dependencies

- <Service>: <what for, where it is configured>
