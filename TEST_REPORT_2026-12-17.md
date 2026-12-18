# Shadow project test report

17 December 2026 · macOS · Git base `9779d54` with existing local changes

**183 passed, 0 failed, 2 skipped in pytest. End-to-end verification remains incomplete.** A separate host subtitle check failed. The desktop windows opened offscreen and closed after testing.

| Component | Passed | Skipped | Final run |
|---|---:|---:|---:|
| Android Controller | 17 | 2 | 0.38 s |
| Downloader | 62 | 0 | 3.85 s |
| Translator desktop | 84 | 0 | 1.46 s |
| Translator worker on host | 20 | 0 | 0.08 s |

Both full runs produced the same counts. The totals count each test once. No Gemini CLI, project integration or matching report was found. These results cover the local Shadow repository.

## Runtime checks

- Downloader and Translator each displayed their main window using Qt offscreen. Android Controller passed its built-in smoke test using the Translator environment. The controller's own environment lacks PySide6. The final Android pytest run used the Downloader environment.
- The worker check passed Compose validation, Python compilation and 20 host tests. Git whitespace validation passed.
- Translator startup stopped during Docker Buildx activity-file creation. The session also denied Docker socket access. Container startup, live Qwen translation, Whisper transcription, narration and video export remain unverified. The host tests use mocks for parts of the media pipeline.
- The host subtitle check failed Khmer shaping for ពិភពលោក. Fontconfig selected LastResort for the requested Noto Sans Khmer character set even with a writable cache. FFmpeg was absent from PATH. The Dockerfile installs FFmpeg and Noto fonts, so the host failure does not establish a container defect.
- Android skipped device status, screenshot and hierarchy verification plus the file transfer round trip. No test serial was configured and ADB could not bind its listener.

## Remaining verification

1. With Docker Desktop access, run `./shadow_translator_docker/start.sh verify` to build the worker and test Khmer and Chinese rendering in the image.
2. Run `./start.sh translator` and process a short test clip. Check the transcript, translated captions, narration and exported video.
3. With a booted test emulator and working ADB, set `SHADOW_TEST_SERIAL` to its serial and rerun the controller integration tests.

## Individual test results


### shadow-android-controller


#### `tests/test_core.py`

- Passed  `test_device_list_includes_unauthorized_and_model`
- Passed  `test_command_validation_and_shell_escaping`
- Passed  `test_shared_path_rejects_out_of_scope[/data/data]`
- Passed  `test_shared_path_rejects_out_of_scope[/sdcard/../data]`
- Passed  `test_shared_path_rejects_out_of_scope[/sdcard/a\nname]`
- Passed  `test_shared_path_rejects_out_of_scope[/sdcard2]`
- Passed  `test_sqlite_settings_history_and_workflow_persist`
- Passed  `test_workflow_rejects_invalid_steps[steps0]`
- Passed  `test_workflow_rejects_invalid_steps[steps1]`
- Passed  `test_workflow_rejects_invalid_steps[steps2]`
- Passed  `test_workflow_rejects_invalid_steps[steps3]`
- Passed  `test_workflow_rejects_invalid_steps[steps4]`
- Passed  `test_workflow_cancel_and_foreground_validation`
- Passed  `test_ldplayer_list_and_index_validation`
- Passed  `test_workflow_rejects_coordinates_outside_the_test_application`

#### `tests/test_desktop.py`

- Passed  `test_open_navigate_and_persist`
- Passed  `test_live_preview_uses_actual_frame_dimensions`

#### `tests/test_device_integration.py`

- Skipped  `test_live_emulator_status_frame_and_hierarchy`
- Skipped  `test_live_emulator_transfer_round_trip`

### shadow_downloader


#### `tests/test_config_and_paths.py`

- Passed  `test_portable_filename_components[A<>:"/\\|?*B-A_________B]`
- Passed  `test_portable_filename_components[CON.txt-_CON.txt]`
- Passed  `test_portable_filename_components[LPT1-_LPT1]`
- Passed  `test_portable_filename_components[..-_]`
- Passed  `test_portable_filename_components[name. -name]`
- Passed  `test_portable_filename_components[\u1780\u1798\u17d2\u1796\u17bb\u1787\u17b6-\u1780\u1798\u17d2\u1796\u17bb\u1787\u17b6]`
- Passed  `test_portable_filename_components[a\x00b-a_b]`
- Passed  `test_template_expansion`
- Passed  `test_unsafe_or_invalid_template[../{ID}.{ext}]`
- Passed  `test_unsafe_or_invalid_template[/{ID}.{ext}]`
- Passed  `test_unsafe_or_invalid_template[{Unknown}_{ID}.{ext}]`
- Passed  `test_unsafe_or_invalid_template[{ID!r}.{ext}]`
- Passed  `test_unsafe_or_invalid_template[C:\\{ID}.{ext}]`
- Passed  `test_unsafe_or_invalid_template[file.{ext}]`
- Passed  `test_config_round_trip_and_invalid_json`
- Passed  `test_native_archive_duplicate_detection`

#### `tests/test_table_removal_and_ui.py`

- Passed  `test_platform_isolation_and_persistence`
- Passed  `test_selection_and_all_removal_paths`
- Passed  `test_download_all_queues_only_remaining_visible_rows`
- Passed  `test_shift_range_selection`
- Passed  `test_mixed_workspace_filters_and_persists_profiles`
- Passed  `test_platform_selector_switches_workspace_without_losing_state`
- Passed  `test_select_listed_only_changes_visible_videos`
- Passed  `test_legacy_mixed_workspace_links_are_restored`
- Passed  `test_profile_groups_filter_unique_videos_and_keep_full_source_names`
- Passed  `test_stopping_fetch_marks_active_and_waiting_profiles_cancelled`
- Passed  `test_checkbox_icons_track_mixed_selection_and_preserve_sort`
- Passed  `test_all_selection_menu_can_include_hidden_videos`
- Passed  `test_platform_dropdown_allows_mouse_selection`
- Passed  `test_profile_view_is_modeless_and_tracks_only_its_source`
- Passed  `test_profile_downloads_use_saved_overrides_and_inherit_updates`
- Passed  `test_profile_list_shows_totals_and_live_progress_without_double_counting`
- Passed  `test_activity_log_opens_separate_live_window`
- Passed  `test_profile_numbering_and_checkbox_downloads`
- Passed  `test_batch_quality_and_output_overrides_are_scoped_to_new_jobs`

#### `tests/test_txt_and_filters.py`

- Passed  `test_txt_round_trip`
- Passed  `test_txt_buttons`
- Passed  `test_early_range_options_and_inclusive_live_filter`
- Passed  `test_pasted_urls_fetch_multiple_profiles_in_one_request`
- Passed  `test_clipboard_paste_detects_platform_and_fetches_links`
- Passed  `test_clipboard_ignores_comments_and_does_not_guess_from_lookalike_host`
- Passed  `test_save_links_dialog_exports_input_profiles_only`
- Passed  `test_output_settings_preview_matches_selected_layout`
- Passed  `test_save_multiple_markdown_profile_links_once`
- Passed  `test_profile_preview_shows_submitted_handle`
- Passed  `test_save_links_creates_one_named_file_for_each_profile`
- Passed  `test_profile_link_names_do_not_overwrite_on_case_insensitive_volumes`
- Passed  `test_download_settings_wrap_long_paths_at_narrow_width`

#### `tests/test_website_preview.py`

- Passed  `test_catalog_lists_local_episode_pages_and_exposed_media`
- Passed  `test_direct_media_preview_does_not_read_video_body`
- Passed  `test_website_preview_can_submit_only_checked_links`
- Passed  `test_html_without_declared_encoding_preserves_khmer_titles`

#### `tests/test_workers.py`

- Passed  `test_profile_worker_expands_flat_entries_with_missing_metadata`
- Passed  `test_ordered_uploads_end_early_but_unordered_feeds_keep_scanning`
- Passed  `test_format_preferences_and_fallback`
- Passed  `test_download_hooks_final_path_and_native_preference`
- Passed  `test_archive_hit_skips_media_download`
- Passed  `test_ui_failure_and_retry_completes_at_100`
- Passed  `test_pause_and_resume_or_cancel_during_progress[False]`
- Passed  `test_pause_and_resume_or_cancel_during_progress[True]`
- Passed  `test_browser_profile_option_uses_named_browser_profile`
- Passed  `test_fetch_progress_tracks_sources_and_continues_after_failure`

### shadow_translator


#### `tests/test_docker_worker.py`

- Passed  `test_desktop_docker_worker_maps_exports_back_to_host`
- Passed  `test_native_window_shows_auto_qwen_model`
- Passed  `test_export_mp4_reuses_auto_review_after_relaunch`
- Passed  `test_retranslate_selected_queues_checked_completed_jobs`
- Passed  `test_one_start_uses_matching_corrected_subtitles_per_video`

#### `tests/test_ffmpeg_commands.py`

- Passed  `test_audio_extraction`
- Passed  `test_escaped_hard_subtitle_filter[source0-C:/Users/Test Media/O'Neil [1].ass]`
- Passed  `test_escaped_hard_subtitle_filter[source1-/Users/Test Media/\u0110ara's [1],test;\u5b57\u5e55.ass]`
- Passed  `test_escaped_hard_subtitle_filter[source2-/Users/Test\\Media/\u5b57\u5e55.ass]`
- Passed  `test_soft_subtitle_track_language_and_codec`
- Passed  `test_dub_mixes_audio_uses_ducking_and_handles_silent_input`
- Passed  `test_tts_client_saves_with_khmer_voice`
- Passed  `test_narration_places_audio_on_cue_and_pads_silence`
- Passed  `test_narration_retries_with_backoff_and_falls_back_to_alternate_voice`
- Passed  `test_narration_raises_when_all_voices_fail`
- Passed  `test_whisper_locks_chinese_word_timing_and_cuda_fallback`
- Passed  `test_mocked_video_pipeline_and_edit_render`
- Passed  `test_subtitle_only_pipeline_cannot_invoke_media_tools`
- Passed  `test_ffprobe_and_subprocess_progress_are_mocked`
- Passed  `test_selected_language_controls_subtitle_metadata_and_exports`
- Passed  `test_media_probe_and_waveform_without_ffmpeg`
- Passed  `test_failed_translation_resumes_previous_transcription_and_cues`

#### `tests/test_folder_scanner_and_paths.py`

- Passed  `test_single_and_folder_scan`
- Passed  `test_output_mirror_and_flat_collision`
- Passed  `test_two_inputs_using_same_explicit_destination`
- Passed  `test_windows_macos_sanitization[CON-_CON]`
- Passed  `test_windows_macos_sanitization[lpt1.txt-_lpt1.txt]`
- Passed  `test_windows_macos_sanitization[AUX.-_AUX]`
- Passed  `test_windows_macos_sanitization[..-_]`
- Passed  `test_windows_macos_sanitization[a<>:"/\\|?*b-a_________b]`
- Passed  `test_windows_macos_sanitization[\u4e2d\u6587 \u1797\u17b6\u179f\u17b6\u1781\u17d2\u1798\u17c2\u179a-\u4e2d\u6587 \u1797\u17b6\u179f\u17b6\u1781\u17d2\u1798\u17c2\u179a]`
- Passed  `test_windows_macos_sanitization[a\x00b-a_b]`
- Passed  `test_filename_limit_respects_unicode`
- Passed  `test_config_persistence`
- Passed  `test_output_mapping_reserves_existing_nondefault_language_review`
- Passed  `test_legacy_provider_falls_back_to_offline[OpenAI-Compatible LLM]`
- Passed  `test_legacy_provider_falls_back_to_offline[Google Translate (Free)]`
- Passed  `test_legacy_provider_falls_back_to_offline[unknown]`

#### `tests/test_srt_and_translator.py`

- Passed  `test_timestamp_round_trip[00:00:00,000-0]`
- Passed  `test_timestamp_round_trip[01:02:03,456-3723456]`
- Passed  `test_timestamp_round_trip[120:00:00,001-432000001]`
- Passed  `test_invalid_timestamps[-1:00:00,000]`
- Passed  `test_invalid_timestamps[00:61:00,000]`
- Passed  `test_invalid_timestamps[00:00:01,3]`
- Passed  `test_bilingual_srt_and_edits`
- Passed  `test_utf16_subtitles_and_invalid_cues`
- Passed  `test_ass_style_and_override_safety`
- Passed  `test_chunks_retry_and_log`
- Passed  `test_google_routes_variant_and_khmer_response[\u9019\u500b\u570b\u5bb6-Auto-Detect Chinese-zh-TW]`
- Passed  `test_google_routes_variant_and_khmer_response[\u8fd9\u4e2a\u56fd\u5bb6-Auto-Detect Chinese-zh-CN]`
- Passed  `test_google_routes_variant_and_khmer_response[\u9019\u500b\u570b\u5bb6-Simplified Chinese-zh-CN]`
- Passed  `test_google_routes_variant_and_khmer_response[\u8fd9\u4e2a\u56fd\u5bb6-Traditional Chinese-zh-TW]`
- Passed  `test_ollama_provider_uses_only_loopback_and_preserves_context`
- Passed  `test_ollama_rejects_alternate_endpoints[https://example.org/v1]`
- Passed  `test_ollama_rejects_alternate_endpoints[http://localhost:1234/v1]`
- Passed  `test_ollama_rejects_alternate_endpoints[http://localhost.example.org:11434/v1]`
- Passed  `test_ollama_rejects_alternate_endpoints[http://127.0.0.1:11434/v1]`
- Passed  `test_ollama_rejects_cloud_models_and_does_not_follow_redirects`
- Passed  `test_google_uses_selected_target_language`
- Passed  `test_provider_rate_limit_uses_longer_retry_intervals`
- Passed  `test_offline_translator_uses_cached_model_and_chinese_scripts`

#### `tests/test_ui_and_batch_worker.py`

- Passed  `test_switch_modes_choose_file_and_scan_folder`
- Passed  `test_remove_selected_before_start_and_capture_progress`
- Passed  `test_failed_retry_and_subtitle_editor_round_trip`
- Passed  `test_pause_and_cancel_pending_and_active`
- Passed  `test_queue_filters_select_visible_and_preview_output`
- Passed  `test_subtitle_search_shows_khmer_preview_and_retains_all_cues`
- Passed  `test_activity_log_is_a_reusable_live_window`
- Passed  `test_language_switch_and_file_monitor_use_only_their_job`
- Passed  `test_settings_wrap_long_provider_values_on_narrow_windows`
- Passed  `test_monitor_shows_steps_real_counts_and_provider_wait`
- Passed  `test_gui_reuses_failed_transcript_after_settings_change[Retry Failed-auto]`
- Passed  `test_gui_reuses_failed_transcript_after_settings_change[Start Translation-auto]`
- Passed  `test_gui_reuses_failed_transcript_after_settings_change[Retry Failed-zh]`
- Passed  `test_monitor_failure_buttons_follow_state`
- Passed  `test_offline_settings_reports_local_readiness[False-False-missing dependencies]`
- Passed  `test_offline_settings_reports_local_readiness[True-False-cache missing or incomplete]`
- Passed  `test_offline_settings_reports_local_readiness[True-True-ready]`
- Passed  `test_logs_show_live_stage_cue_counts_and_terminal_state`
- Passed  `test_per_file_monitor_pause_resume_cancel_and_remove`
- Passed  `test_log_groups_cue_warnings_but_preserves_details`
- Passed  `test_import_translated_srt_preserves_source_and_timing`
- Passed  `test_live_voice_render_and_save_progress`
- Passed  `test_eta_uses_only_work_since_resume_and_resets_per_stage`

### shadow_translator_docker


#### `tests/test_pipeline.py`

- Passed  `test_checkpoint_resumes_auto_as_chinese_and_reuses_whisper_after_variant_change`
- Passed  `test_video_exports_and_subtitle_rerender_skip_engines`
- Passed  `test_native_worker_exports_one_file_per_input[clip.WEBM-.hard-km.mp4]`
- Passed  `test_native_worker_exports_one_file_per_input[lesson.srt-.km.srt]`
- Passed  `test_khmer_video_has_one_mp4_with_burned_text_and_dubbed_audio`
- Passed  `test_retranslate_reuses_completed_legacy_review_without_whisper`
- Passed  `test_voiceover_outage_still_exports_the_corrected_video`
- Passed  `test_narration_cache_reuses_audio_after_a_retry`
- Passed  `test_resolve_voice_profile_character_presets`
- Passed  `test_speech_clip_falls_back_to_alternate_voice_then_offline_khmer_tts`
- Passed  `test_repairs_only_flagged_cues_in_resumed_translations`
- Passed  `test_narration_refits_long_speech_and_keeps_cue_boundaries`
- Passed  `test_media_reports_real_output_time_and_only_finishes_on_success`
- Passed  `test_voice_counters_do_not_drop_fast_cached_cues`

#### `tests/test_providers.py`

- Passed  `test_model_selection_prefers_family_then_size`
- Passed  `test_chat_uses_internal_host_and_disables_thinking`
- Passed  `test_tags_filters_cloud_and_rejects_remote_url`
- Passed  `test_qwen_retries_suspicious_output_with_shorter_budget`
- Passed  `test_khmer_auto_selects_strongest_multilingual_model_and_enforces_script`
- Passed  `test_khmer_translation_uses_adjacent_dialogue_as_context_only`
