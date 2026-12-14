> **Stand Oktober 2026:** Das Paket ist in dieses Repository integriert (`CLAUDE.md`, `.claude/`, `docs/plan/`
> liegen im Wurzelverzeichnis). WP2–WP5 sind implementiert; der Status je Meilenstein steht am Ende jeder
> Spezifikation, neue Entscheidungen (D-015 bis D-023) in `DECISIONS.md`. Offene Punkte für dich: D-010
> bestätigen, eigene Fallstudie unter `cases/` ergänzen. (Die ER2025-Eingaben liegen inzwischen als Fälle
> `eval/cases/R` und `eval/cases/T1`–`T5` im Evaluationsmodul; `eval/regression/` ist entfernt.)

# Anleitung: Paket in Claude Code verwenden

## 1. Dateien ins Repo kopieren
Den Inhalt dieses Ordners in das Wurzelverzeichnis von `MAL-LLM_Backend` kopieren:

```
CLAUDE.md                          → Projektgedächtnis, wird in jeder Sitzung automatisch geladen
docs/plan/README.md                → Reihenfolge und Arbeitsregeln
docs/plan/DECISIONS.md             → Entscheidungslog (ADR)
docs/plan/WP2_lco_foundation.md    → Grundlage (LCO, Protokoll, Speicher, LLM-Schicht)
docs/plan/WP3_stage1_dsl_copilot.md
docs/plan/WP4_stage2_instance_copilot.md
docs/plan/WP5_stage3_simulation_copilot.md
docs/plan/GCP_SETUP.md             → Google-Cloud-Ressourcen
.claude/skills/implement-wp/       → Befehl /implement-wp
.claude/agents/spec-reviewer.md    → Prüf-Subagent am Ende eines WPs
```
Diese Anleitung selbst muss nicht ins Repo.

## 2. Arbeiten
1. Branch anlegen, z. B. `wp2-lco`, und Claude Code im Repo starten.
2. `/implement-wp WP2` eingeben. Claude Code liest Spezifikation und Entscheidungen, schlägt einen Plan für den
   ersten offenen Meilenstein vor, wartet auf deine Freigabe, implementiert, testet, hakt ab und committet.
3. Nach jedem Meilenstein `/clear` und mit `/implement-wp WP2` weitermachen. Der Fortschritt steht in den
   Checkboxen der Spezifikation, nicht im Chatverlauf.
4. Reihenfolge: WP2 → WP3 → WP4 → WP5. WP2 ist Voraussetzung, weil alle drei Stufen das LCO nutzen.

## 3. Was du noch liefern oder entscheiden musst
- **D-004 Speicher** (Cloud SQL Postgres + Cloud Storage) und **D-005 Vertex AI** sind als PROPOSED markiert.
  Wenn du einverstanden bist, in `DECISIONS.md` auf ACCEPTED setzen.
- **D-008/D-009** (Patch-basierter Retry, separater Rationale-Aufruf), **D-012** (synchrone API bis WP6) und
  **D-014** (alle aktiven Upstream-Entscheidungen im Kontext) ebenfalls PROPOSED, bitte bestätigen.
- **D-010** (Simulationsmethode) entscheidet Claude Code in WP5 M1 und fragt dich dann.
- **WP3 M9:** die fünf MITRE-TTP-Eingaben und Originalausgaben aus der ER2025-Evaluation nach
  `eval/regression/` legen.
- **Fallstudie:** Claude Code baut `cases/demo/` als kleinen Platzhalter. Deinen echten Fall (CTI-Text,
  Systembeschreibung, Analyseabsicht) später daneben legen.
- **Google Cloud:** `GCP_SETUP.md` durchgehen. Für die Integrationstests muss `gcloud` lokal angemeldet sein.
