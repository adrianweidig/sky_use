# SkyUse reliability checks

**82 distinct tests passed** in focused runs against the Freefall code shipped with SkyUse. The test environment used Linux ARM64, Python 3.13.5 and pytest 9.2 with warnings treated as errors. It had a disposable home, a read-only checkout and no external network. The tests used synthetic input, temporary files and loopback sockets.

| Freefall issue | Tests | What the check establishes | Evidence |
| --- | ---: | --- | --- |
| [#17](https://github.com/walidboulanouar/freefall/issues/17) | 14 | In a fresh profile the data directory is private even if the first write creates the cache or run log under a group umask of `0002`. The server still rejects a directory that allows shared writes. | [Profile creation](../vendor/freefall/tests/test_data_dir.py) |
| [#515](https://github.com/walidboulanouar/freefall/issues/515) | 1 | The CLI reads a note containing Japanese text as UTF-8 and writes ASCII JSON to strict Latin-1 stdout. The test runs without installing a particular locale. | [App notes](../vendor/freefall/tests/test_app_notes.py) |
| [#828](https://github.com/walidboulanouar/freefall/issues/828) | 28 | A delayed Return from the prompt preserves all 45 characters. A Return pressed after the grace period, a different key or double Esc can stop input. The test closes its own SQLite store. | [Simulated key events](../vendor/freefall/tests/test_cli_stops_on_refusal.py) |
| [#1955](https://github.com/walidboulanouar/freefall/issues/1955) | 18 | A cancelled endpoint read opens no connection. Benchmark log opening, reading and closing run on workers. A cancelled start restores the planner, closes any late handle and reaps a launched test client. | [Endpoint](../vendor/freefall/tests/test_windows_control.py), [benchmark](../vendor/freefall/tests/test_bench_live.py), [log](../vendor/freefall/tests/test_bench_client.py) and [cleanup](../vendor/freefall/tests/test_bench_client_startup.py) |
| [#2082](https://github.com/walidboulanouar/freefall/issues/2082) | 1 | With separate frame metadata, the selected display must show a change captured after input. Late metadata for old pixels and a fresh change on another display both fail this check. | [Two displays](../vendor/freefall/tests/test_settle_race.py) |
| [#2200](https://github.com/walidboulanouar/freefall/issues/2200) | 3 | Direct tests close each in-memory task store, including when allocating an ID fails. An existing active task survives the failed allocation. | [Task ordering](../vendor/freefall/tests/test_mcp_task_outcome.py) |
| [#2253](https://github.com/walidboulanouar/freefall/issues/2253) | 7 | The pattern sweep calibrates its time limit against a linear reference on the same host. Growth limits and the quadratic control remain in place. The reader and its pipe close after the worker exits. | [Runtime checks](../vendor/freefall/tests/test_gate_backtracking.py) |
| [#2419](https://github.com/walidboulanouar/freefall/issues/2419) | 1 | Local and shared ID counters use separate stores and both close cleanly. The disk-backed store continues counting when reopened. | [ID allocation](../vendor/freefall/tests/test_task_ids_across_sessions.py) |
| [#2528](https://github.com/walidboulanouar/freefall/issues/2528) | 1 | A request on a second event loop uses a distinct HTTP client while the first one is still open. Each client closes on its own loop. | [HTTP lifecycle](../vendor/freefall/tests/test_http_client_loops.py) |
| [#2630](https://github.com/walidboulanouar/freefall/issues/2630) | 8 | Listing tasks or asking for one ID while the app connects cannot cancel a local dry run. A delayed app reply cannot discard a new result. A caller can retrieve the outcome by its original ID. | [MCP handoff](../vendor/freefall/tests/test_mcp_task_outcome.py) |

The Windows control protocol and macOS and Windows key codes were exercised on Linux. Native desktop timing, Windows ACLs and hardware behavior still need platform-specific measurements. The count excludes prior runs of the [instant scroll regressions](../vendor/freefall/tests/test_instant.py). Clients that send no frame metadata still use the legacy acknowledgement rule after a short wait.

<details>
<summary>Reproduce the focused selection on Linux</summary>

Use a disposable, unprivileged environment with the companion's [development dependencies](../vendor/freefall/pyproject.toml) available. Keep loopback enabled. Run from the repository root. The full pattern sweep can take several minutes.

```sh
cd vendor/freefall
export PYTHONPATH="$PWD/src:$PWD/../../scripts:$PWD/../../test"
export PYTEST_DISABLE_PLUGIN_AUTOLOAD=1
python -m pytest -p no:cacheprovider -W error --tb=short \
  tests/test_app_notes.py::test_cli_json_is_ascii_and_works_under_a_latin1_locale \
  tests/test_bench_client.py \
  tests/test_bench_client_startup.py \
  tests/test_bench_live.py::test_bench_picks_bundled_native_client_or_override \
  tests/test_bench_live.py::test_bench_refuses_an_unknown_client_before_any_run \
  tests/test_bench_live.py::test_bench_runs_each_client_and_writes_the_summary \
  tests/test_cli_stops_on_refusal.py::test_a_late_return_after_the_prompt_does_not_cut_the_approved_line \
  tests/test_cli_stops_on_refusal.py::test_a_late_return_the_busy_loop_handles_after_the_grace_window_is_still_the_answer \
  tests/test_cli_stops_on_refusal.py::test_another_key_just_after_the_prompt_still_interrupts_the_line \
  tests/test_cli_stops_on_refusal.py::test_another_key_the_busy_loop_handles_late_is_still_a_takeover \
  tests/test_cli_stops_on_refusal.py::test_esc_twice_during_typing_still_stops_the_run_with_its_own_reason \
  tests/test_cli_stops_on_refusal.py::test_return_actually_pressed_after_the_prompt_grace_interrupts_typing \
  tests/test_cli_stops_on_refusal.py::test_user_takeover_during_typing_stops_the_line_and_queued_enter \
  tests/test_data_dir.py \
  tests/test_gate_backtracking.py \
  tests/test_http_client_loops.py::test_pooled_client_is_not_reused_across_event_loops \
  tests/test_mcp_task_outcome.py::test_a_failed_id_leaves_the_active_task_and_database_unchanged \
  tests/test_mcp_task_outcome.py::test_activating_a_second_task_queues_the_first_in_one_step \
  tests/test_mcp_task_outcome.py::test_adding_a_second_task_without_activating_leaves_the_first_alone \
  tests/test_mcp_task_outcome.py::test_app_task_reads_do_not_cancel_a_local_dry_run \
  tests/test_mcp_task_outcome.py::test_delayed_app_read_cannot_discard_a_newer_local_result \
  tests/test_settle_race.py::test_split_frames_accept_fresh_input_only_on_the_selected_display \
  tests/test_task_ids_across_sessions.py::test_a_store_without_the_brain_counter_still_counts_from_one \
  tests/test_windows_control.py::test_bridge_can_cancel_a_slow_endpoint_read_before_connecting \
  tests/test_windows_control.py::test_bridge_reads_the_endpoint_or_falls_back
```

</details>
