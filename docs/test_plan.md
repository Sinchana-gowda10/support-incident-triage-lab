# Test plan - MobilityTrack v3.0.0

Release v1.1.0 adds feedback synthesis, user stories and in-app help to the v1.0.0 incident lab. This plan
covers the new features and the regression suite that protects the six incident fixes (INC-001 to INC-006).

v3.0.0 adds the LLM layer and its evaluation, Terraform, canary deploys, netcheck and end-to-end tests of the lab itself.
Tests never call a real model: they use a local stub server. The real model runs in `llm-eval.yml`.

## 1. Scope

In scope:

| Area | What is tested | Stories |
|---|---|---|
| Feedback synthesis | Synthetic dataset shape and reproducibility, text cleaning, TF-IDF + KMeans clustering quality, theme labels, links from themes to incidents, weekly trend, generated docs match the analysis | supports all |
| Backlog | Story format, Given/When/Then criteria, RICE arithmetic and priority rule, generated docs up to date | US-01 to US-10 |
| In-app help | "?" tooltips on every field and action (hover, keyboard focus, Escape), Help Center built from KB articles, Known issues page | US-07, US-08, US-09 |
| Regression | Auth, date parsing, idempotent loads, UI script/page ids, tenant isolation, Query vs Scan path, SQL validation | US-01 to US-06 |

Out of scope: real AWS (moto emulates DynamoDB, S3, CloudWatch), load testing beyond the INC-006 latency
drill, browsers other than Chromium, translation, and US-10 (in the backlog and not built).

## 2. Approach

| Level | Tool | Where |
|---|---|---|
| Unit | pytest | `tests/test_feedback.py`, `tests/test_backlog.py`, `tests/test_dates.py`, `tests/test_auth.py` |
| API / integration | pytest + FastAPI TestClient + moto `mock_aws` | `tests/test_help_center.py`, `tests/test_tenant_isolation.py`, `tests/test_query_path.py`, `tests/test_loader.py` |
| Data | pytest + PostgreSQL (pgserver) + DuckDB | `tests/test_sql_validation.py`, `tests/test_athena_style.py` |
| End-to-end UI | Playwright (Chromium, headless) against a live uvicorn server in the moto-mocked fixture | `tests/test_ui_help_e2e.py` |
| Static UI check | pytest (every id the script uses exists in the page) | `tests/test_ui.py` |
| API contract | Postman collection run with newman | `postman/`; CI runs it against the host API and the containerised API |
| On-call scripts | pytest + subprocess (Bash) against a live uvicorn server | `tests/test_oncall_scripts.py` |
| Operations | pytest (SLO math, alert rules, moto CloudWatch alarms, ticket triage, KB generation, status page) | `tests/test_monitoring.py`, `tests/test_tickets.py`, `tests/test_kbgen.py`, `tests/test_status_page.py` |

Principles:

- Each incident has a **fault-reproduction test**: the fault is switched on with `INJECT_FAULTS` and the test
  shows that the old bug comes back. This proves the regression test would catch the bug.
- Generated documents (`feedback_themes.md`, `user_stories.md`) are checked against a fresh recomputation, so
  the numbers in the docs cannot drift from the code.
- Browser tests fail on any uncaught JavaScript error on the page.

## 3. Environments

| Item | Version |
|---|---|
| OS | Windows 11 (developer laptop) |
| Python | 3.12.10 in `.venv` |
| pytest | 9.2.0 |
| Playwright | 1.65.3, Chromium headless |
| FastAPI / uvicorn | 0.166.0 / 0.56.0 |
| moto | in-process `mock_aws`, region ap-south-1 |
| scikit-learn / pandas / numpy | 1.6.1 / 3.1.2 / 2.5.5 |
| Test data | `tests/conftest.py` seed (3 employees, 2 firms, 44 trips); `data/feedback/user_feedback.csv` (150 tickets, seed 7) |

Command: `.venv\Scripts\python -m pytest -q` (Playwright tests need `python -m playwright install chromium` once).

## 4. Entry and exit criteria

Entry:

- The code builds and `python -m triage_lab.feedback` and `python -m triage_lab.backlog` run without errors.
- Chromium is installed for Playwright.
- The v1.0.0 regression suite (47 tests) passes on the release branch before any new work is merged.

Exit (release v1.1.0):

- 100% of automated tests pass, with no skipped tests.
- Every user story with status Done and every incident INC-001 to INC-006 has at least one passing test in the
  traceability matrix below. `tests/test_traceability.py` checks this automatically.
- No uncaught JavaScript errors on `/ui`, `/ui/help` or `/ui/known-issues`.
- Help articles do not show internal Tier 1 routing steps.
- No open P1 or P2 defects. Open known issues are listed on `/ui/known-issues` with a workaround.

## 5. Risks and mitigations

| Risk | Impact | Mitigation |
|---|---|---|
| Feedback data is synthetic, so the themes reflect the generator, not real users | Product decisions based on invented volumes | Stated in `feedback_themes.md`; purity against hidden labels is tested (>= 0.75) so the method, not the numbers, is what is validated |
| KMeans results change with library versions | Theme sizes in docs no longer match | Versions pinned; fixed random seed; test compares docs with recomputation |
| Help Center leaks internal support steps | Customers see routing rules and runbook names | Only Symptom, Cause and Resolution sections are rendered; test asserts "Tier 1" never appears |
| Tooltip markup breaks the existing form | Repeat of INC-004 (Submit does nothing) | `test_script_ids_exist_in_page` plus an end-to-end sign-in, submit and lookup run |
| Browser tests are flaky | False failures block the release | Waits on page state (selectors, URL), not fixed sleeps; one fixed 2.2 s wait only for the token-expiry test |
| moto behaviour differs from real AWS | Bugs only seen in AWS | Same boto3 code path; a run against real AWS is documented in the README |
| Expired token is not renewed by the page (KI-007) | Users see 401 after 60 minutes | Listed as an open known issue with a workaround; behaviour pinned by a test |

## 6. Traceability matrix

### User stories

| Story | Requirement | Automated tests |
|---|---|---|
| US-01 | Bearer scheme accepted in any case; specific 401 codes | `test_auth.py::test_lowercase_bearer_scheme_accepted`, `test_auth.py::test_inc001_fault_reproduces_401`, `test_auth.py::test_expired_token`, `test_auth.py::test_missing_token`, `test_auth.py::test_wrong_scheme`, `test_auth.py::test_tampered_token`, `test_auth.py::test_wrong_client_secret` |
| US-02 | DD-MM-YYYY accepted and stored as ISO; invalid dates 422 | `test_dates.py::test_partner_dmy_date_normalised`, `test_dates.py::test_post_travel_with_partner_dates`, `test_dates.py::test_invalid_dates_rejected`, `test_dates.py::test_post_travel_end_before_start`, `test_dates.py::test_iso_date`, `test_dates.py::test_inc002_fault_rejects_partner_format` |
| US-03 | Re-delivered files skipped; no duplicate trips; safe fix | `test_loader.py::test_redelivered_file_is_skipped`, `test_loader.py::test_same_rows_in_renamed_file_do_not_duplicate`, `test_loader.py::test_inc003_fault_reproduces_duplicates`, `test_dates.py::test_post_travel_is_idempotent_by_natural_key`, `test_sql_validation.py::test_f01_removes_duplicates_with_backup`, `test_sql_validation.py::test_false_flag_identified` |
| US-04 | Submit saves or shows an error; page ids match script | `test_ui.py::test_script_ids_exist_in_page`, `test_ui.py::test_ui_assets_served`, `test_ui.py::test_inc004_fault_detected_by_same_check`, `test_ui_help_e2e.py::test_existing_flows_still_work_with_help` |
| US-05 | Reports only contain the caller's firm; role checks | `test_tenant_isolation.py::test_admin_cannot_request_other_firm`, `test_tenant_isolation.py::test_own_firm_report_only_contains_own_rows`, `test_tenant_isolation.py::test_viewer_cannot_run_report`, `test_tenant_isolation.py::test_viewer_cannot_create_travel`, `test_tenant_isolation.py::test_employee_of_other_firm_is_404`, `test_tenant_isolation.py::test_inc005_fault_leaks_other_firm` |
| US-06 | Tenant-scoped GSI Query, operation logged | `test_query_path.py::test_fixed_path_uses_query`, `test_query_path.py::test_query_is_tenant_scoped`, `test_query_path.py::test_request_log_records_ddb_operation`, `test_query_path.py::test_inc006_fault_scans_whole_table` |
| US-07 | "?" on every field and action; hover, focus, Escape; flows unchanged | `test_help_center.py::test_every_field_and_action_has_help`, `test_ui_help_e2e.py::test_every_field_and_action_has_a_help_icon`, `test_ui_help_e2e.py::test_tooltip_on_hover_and_focus_and_escape`, `test_ui_help_e2e.py::test_keyboard_user_can_tab_to_help`, `test_ui_help_e2e.py::test_clicking_help_in_label_keeps_focus_on_icon`, `test_ui_help_e2e.py::test_existing_flows_still_work_with_help` |
| US-08 | Help Center lists KB-001 to KB-006; public sections only; 404 | `test_help_center.py::test_help_center_lists_every_kb_article`, `test_help_center.py::test_article_shows_public_sections_only`, `test_help_center.py::test_unknown_article_is_404_with_link_back`, `test_help_center.py::test_article_html_is_escaped`, `test_ui_help_e2e.py::test_help_center_lists_articles_and_opens_one` |
| US-09 | Known issues with status, workaround and KB link | `test_help_center.py::test_known_issues_page`, `test_ui_help_e2e.py::test_known_issues_page_shows_status_and_workarounds`, `test_ui_help_e2e.py::test_known_issue_ki007_expired_token_reproduces` |
| US-10 | 183-day early alert | Not built (backlog). No tests yet. |

### Incidents

| Incident | Fault-reproduction test | Regression tests | Story |
|---|---|---|---|
| INC-001 | `test_auth.py::test_inc001_fault_reproduces_401` | `test_auth.py::test_lowercase_bearer_scheme_accepted` | US-01 |
| INC-002 | `test_dates.py::test_inc002_fault_rejects_partner_format` | `test_dates.py::test_partner_dmy_date_normalised`, `test_dates.py::test_post_travel_with_partner_dates` | US-02 |
| INC-003 | `test_loader.py::test_inc003_fault_reproduces_duplicates` | `test_loader.py::test_redelivered_file_is_skipped`, `test_sql_validation.py::test_summary_counts`, `test_sql_validation.py::test_each_validation_query` | US-03 |
| INC-004 | `test_ui.py::test_inc004_fault_detected_by_same_check` | `test_ui.py::test_script_ids_exist_in_page`, `test_ui_help_e2e.py::test_existing_flows_still_work_with_help` | US-04 |
| INC-005 | `test_tenant_isolation.py::test_inc005_fault_leaks_other_firm` | `test_tenant_isolation.py::test_admin_cannot_request_other_firm`, `test_tenant_isolation.py::test_own_firm_report_only_contains_own_rows` | US-05 |
| INC-006 | `test_query_path.py::test_inc006_fault_scans_whole_table` | `test_query_path.py::test_fixed_path_uses_query`, `test_query_path.py::test_query_is_tenant_scoped` | US-06 |

### Supporting analysis

| Artifact | Tests |
|---|---|
| Feedback themes (`docs/product/feedback_themes.md`) | `test_feedback.py::test_dataset_shape_and_columns`, `test_feedback.py::test_committed_csv_matches_generator`, `test_feedback.py::test_clean`, `test_feedback.py::test_label_rules_whole_word_and_fallback`, `test_feedback.py::test_purity_helper`, `test_feedback.py::test_themes_cover_every_ticket`, `test_feedback.py::test_clustering_recovers_latent_themes`, `test_feedback.py::test_each_incident_linked_to_its_theme`, `test_feedback.py::test_how_to_theme_has_no_incident`, `test_feedback.py::test_incident_week_spike`, `test_feedback.py::test_written_outputs_match_analysis` |
| User stories (`docs/product/user_stories.md`) | `test_backlog.py::test_stories_have_format_criteria_and_rice`, `test_backlog.py::test_every_incident_has_a_story`, `test_backlog.py::test_committed_docs_are_up_to_date` |
| Athena-style evidence queries | `test_athena_style.py::test_athena_queries`, `test_athena_style.py::test_path_pseudo_column_is_s3_uri` |
| SQL safe fix (INC-003 follow-up) | `test_sql_validation.py::test_f02_and_f03_quarantine` |
| This matrix | `test_traceability.py::test_matrix_references_real_tests`, `test_traceability.py::test_every_story_and_incident_is_traced`, `test_traceability.py::test_all_test_functions_are_traced` |

### v2.0.0 operations

| Area | Tests |
|---|---|
| On-call toolkit (`scripts/oncall/*.sh`, `scripts/secret_scan.sh`): exit codes and output | `test_oncall_scripts.py::test_log_triage_summarises_incident_logs_and_matches_python_p95`, `test_oncall_scripts.py::test_log_triage_exit_1_when_server_errors`, `test_oncall_scripts.py::test_log_triage_time_window_and_route_filter`, `test_oncall_scripts.py::test_log_triage_error_exit_codes`, `test_oncall_scripts.py::test_probe_passes_against_healthy_api`, `test_oncall_scripts.py::test_probe_detects_inc001_lowercase_bearer_401`, `test_oncall_scripts.py::test_probe_latency_threshold_and_usage`, `test_oncall_scripts.py::test_probe_unreachable_api_fails`, `test_oncall_scripts.py::test_sysinfo_ports_and_thresholds`, `test_oncall_scripts.py::test_sysinfo_usage_errors`, `test_oncall_scripts.py::test_secret_scan_flags_keys_and_allows_demo_values` |
| SLIs / SLOs, error budgets, alert rules, CloudWatch filters and alarms (`monitoring/slo.yaml`) | `test_monitoring.py::test_percentile_nearest_rank`, `test_monitoring.py::test_status_selectors`, `test_monitoring.py::test_error_budget_math`, `test_monitoring.py::test_slo_report_pass_and_fail`, `test_monitoring.py::test_latency_slo_and_window`, `test_monitoring.py::test_alert_rules_thresholds`, `test_monitoring.py::test_latency_and_stale_rules`, `test_monitoring.py::test_rules_on_recorded_v1_drill_logs`, `test_monitoring.py::test_read_logs_skips_torn_lines`, `test_monitoring.py::test_cloudwatch_filters_and_alarm_states`, `test_monitoring.py::test_freshness_from_registry`, `test_monitoring.py::test_cli_slo_report_and_alerts` |
| Status page generator (synthetic monitoring) | `test_status_page.py::test_parse_probe_lines`, `test_status_page.py::test_uptime_and_history_cap`, `test_status_page.py::test_render_sections_and_degraded_banner`, `test_status_page.py::test_render_escapes_and_handles_bad_history` |
| Ticket triage, lifecycle, SLA clock, escalation records | `test_tickets.py::test_classify`, `test_tickets.py::test_question_with_failure_signal_is_not_howto`, `test_tickets.py::test_first_response_uses_only_public_kb_sections`, `test_tickets.py::test_business_hours_clock`, `test_tickets.py::test_due_times_follow_policy`, `test_tickets.py::test_lifecycle_and_timestamps`, `test_tickets.py::test_invalid_transitions_and_empty_text`, `test_tickets.py::test_sla_status_pending_at_risk_breached`, `test_tickets.py::test_ingest_feedback_accuracy_and_reports`, `test_tickets.py::test_escalation_record`, `test_tickets.py::test_tickets_cli` |
| KB draft + post-incident review generation, Help Center contract, LLM guardrail | `test_kbgen.py::test_draft_parses_with_help_center_parser`, `test_kbgen.py::test_drafts_pass_help_center_routes`, `test_kbgen.py::test_draft_content_comes_from_records`, `test_kbgen.py::test_post_incident_review`, `test_kbgen.py::test_generation_is_deterministic_and_committed_drafts_are_current`, `test_kbgen.py::test_section_coverage_against_hand_written`, `test_kbgen.py::test_unknown_incident`, `test_kbgen.py::test_llm_skipped_without_key`, `test_kbgen.py::test_guardrail_rejects_invented_facts`, `test_kbgen.py::test_llm_rewrite_accepted_and_rejected` |

### v3.0.0

| Area | Tests |
|---|---|
| Canary rollout, SLO check, automatic rollback | `test_canary.py::test_limits_come_from_slo_yaml`, `test_canary.py::test_judge_needs_a_pattern_not_a_blip`, `test_canary.py::test_split_conf`, `test_canary.py::test_healthy_candidate_is_promoted`, `test_canary.py::test_error_breach_rolls_back_at_the_first_step`, `test_canary.py::test_latency_breach_and_failed_start_roll_back`, `test_canary.py::test_compose_commands`, `test_canary.py::test_canary_cli_exit_code_follows_expectation` |
| Network diagnosis script | `test_netcheck.py::test_netcheck_passes_for_http_and_tcp`, `test_netcheck.py::test_netcheck_names_the_failing_layer`, `test_netcheck.py::test_netcheck_latency_limit`, `test_netcheck.py::test_netcheck_tls_expiry`, `test_netcheck.py::test_netcheck_usage_errors` |
| Lab end to end: seed, SFTP ingest, traffic, all incident drills, report | `test_lab_end_to_end.py::test_seed_and_ingest_load_every_layer`, `test_lab_end_to_end.py::test_generated_data_is_deterministic`, `test_lab_end_to_end.py::test_monitoring_traffic_mix`, `test_lab_end_to_end.py::test_incident_drill_detects_and_validates`, `test_lab_end_to_end.py::test_inc006_drill_measures_scan_against_query`, `test_lab_end_to_end.py::test_report_collects_measured_facts` |
| Status page incl. deploys and evaluation | `test_status_page.py::test_parse_probe_lines`, `test_status_page.py::test_uptime_and_history_cap`, `test_status_page.py::test_render_sections_and_degraded_banner`, `test_status_page.py::test_render_escapes_and_handles_bad_history`, `test_status_page.py::test_deploy_and_evaluation_sections` |
| LLM layer: client, guardrails, retrieval, token budget, three tasks, fallback | `test_llm_layer.py::test_client_sends_openai_format_and_logs_tokens`, `test_llm_layer.py::test_client_retries_then_gives_up`, `test_llm_layer.py::test_redaction_of_emails_and_secrets`, `test_llm_layer.py::test_injection_detection_on_the_dev_set`, `test_llm_layer.py::test_parse_json_validates_schema`, `test_llm_layer.py::test_retrieval_finds_similar_history_without_eval_tickets`, `test_llm_layer.py::test_token_budget_drops_the_weakest_context`, `test_llm_layer.py::test_triage_uses_llm_redacts_and_neutralises`, `test_llm_layer.py::test_triage_repairs_once_then_falls_back_to_rules`, `test_llm_layer.py::test_policy_step_overrules_the_model_and_the_ticket`, `test_llm_layer.py::test_every_prompt_version_builds`, `test_llm_layer.py::test_ticket_store_records_the_path`, `test_llm_layer.py::test_ticket_db_from_v2_gets_new_columns`, `test_llm_layer.py::test_kb_draft_from_llm_is_rendered_and_parsed`, `test_llm_layer.py::test_kb_draft_with_invented_facts_is_repaired_or_replaced`, `test_llm_layer.py::test_escalation_summary_llm_and_fallback` |
| Terraform, compose and drill configuration consistency (INC-007 regression) | `test_infra.py::test_terraform_defines_the_tables_bucket_and_indexes_the_app_uses`, `test_infra.py::test_terraform_covers_every_alert_rule`, `test_infra.py::test_terraform_never_targets_real_aws`, `test_infra.py::test_inc007_drill_uses_a_hostname_that_is_not_a_service`, `test_infra.py::test_compose_configuration_only_names_existing_services`, `test_infra.py::test_broken_release_breaks_an_existing_name`, `test_infra.py::test_inc007_cause_is_in_the_request_log_but_not_in_the_response` |
| Evaluation: frozen test set, no overlap with tuning data, metrics, grounding | `test_evaluate.py::test_test_set_is_frozen_and_well_formed`, `test_evaluate.py::test_test_set_does_not_overlap_tuning_data`, `test_evaluate.py::test_score_arithmetic`, `test_evaluate.py::test_grounding_flags_unsupported_claims`, `test_evaluate.py::test_eval_cli_runs_rules_and_resumes`, `test_evaluate.py::test_headline_picks_the_policy_corrected_llm_row` |
