"""GTK4/libadwaita GUI for Package Purger."""

from __future__ import annotations

import os
import platform
import re
import subprocess
import threading
from pathlib import Path

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
gi.require_version("Pango", "1.0")
from gi.repository import Adw, GLib, Gio, Gtk, Gdk, Pango

from .. import __version__
from .. import appimage, candidates, operations, os_detect, pacman, paths, scanner, snapshots, trash, journal, update_check
from .. import text as ui_text
from .. import flatpak
from .. import config as app_config
from .. import mtp
from ..privilege import privileged, child_env
from ..log_setup import setup_logging, get_logger, install_excepthook, get_log_dir, get_log_file


__all__ = [
    'platform',
    'subprocess',
    'Pango',
    '__version__',
    'appimage',
    'candidates',
    'operations',
    'pacman',
    'scanner',
    'trash',
    'journal',
    'update_check',
    'ui_text',
    'flatpak',
    'privileged',
    'child_env',
    'get_log_dir',
    'get_log_file',
    'pkg_icons',
    'GObject',
    'PurgeGroup',
    'RecoveryEntryItem',
    'RecoveryPathItem',
]

from ._compat import rebind
from .tabs.uninstall import _build_uninstall_group as _uninstall__build_uninstall_group
from .tabs.uninstall import _on_self_uninstall_clicked as _uninstall__on_self_uninstall_clicked
from .tabs.uninstall import _on_self_uninstall_confirmed as _uninstall__on_self_uninstall_confirmed
from .tabs.uninstall import _on_self_uninstall_leftovers_choice as _uninstall__on_self_uninstall_leftovers_choice
from .tabs.uninstall import _on_self_uninstall_appimage_choice as _uninstall__on_self_uninstall_appimage_choice
from .tabs.uninstall import _start_self_uninstall as _uninstall__start_self_uninstall
from .tabs.uninstall import _on_self_uninstall_finished as _uninstall__on_self_uninstall_finished
from .tabs.uninstall import _quit_after_self_uninstall as _uninstall__quit_after_self_uninstall
from .tabs.settings import _save_gui_setting as _settings__save_gui_setting
from .tabs.settings import _user_protected_paths as _settings__user_protected_paths
from .tabs.settings import _sync_extra_protected_paths as _settings__sync_extra_protected_paths
from .tabs.settings import _sync_relax_systemd as _settings__sync_relax_systemd
from .tabs.settings import _apply_relax_systemd as _settings__apply_relax_systemd
from .tabs.settings import _on_relax_systemd_toggled as _settings__on_relax_systemd_toggled
from .tabs.settings import _apply_extra_protected_paths as _settings__apply_extra_protected_paths
from .tabs.settings import _add_user_protected_path as _settings__add_user_protected_path
from .tabs.settings import _remove_user_protected_path as _settings__remove_user_protected_path
from .tabs.settings import _refresh_user_protected_rows as _settings__refresh_user_protected_rows
from .tabs.settings import _browse_protected_path as _settings__browse_protected_path
from .tabs.settings import _apply_trash_retention as _settings__apply_trash_retention
from .tabs.settings import _apply_logging as _settings__apply_logging
from .tabs.settings import _clear_settings_container as _settings__clear_settings_container
from .tabs.settings import _rebuild_settings_subtabs as _settings__rebuild_settings_subtabs
from .tabs.settings import _reset_settings as _settings__reset_settings
from .tabs.settings import _copy_diagnostics as _settings__copy_diagnostics
from .tabs.settings import _on_log_level_changed as _settings__on_log_level_changed
from .tabs.settings import _open_log_file as _settings__open_log_file
from .tabs.settings import _copy_config_path as _settings__copy_config_path
from .tabs.settings import _export_settings_payload as _settings__export_settings_payload
from .tabs.settings import _write_settings_export as _settings__write_settings_export
from .tabs.settings import _export_settings as _settings__export_settings
from .tabs.settings import _read_settings_import as _settings__read_settings_import
from .tabs.settings import _apply_settings_import as _settings__apply_settings_import
from .tabs.settings import _import_settings as _settings__import_settings
from .tabs.settings import _open_log_folder as _settings__open_log_folder
from .tabs.settings import _open_config_folder as _settings__open_config_folder
from .tabs.settings import _ as _settings__
from .tabs.settings import _combo_row_string as _settings__combo_row_string
from .tabs.settings import _set_combo_row_string as _settings__set_combo_row_string
from .tabs.settings import _apply_gui_settings_to_ui as _settings__apply_gui_settings_to_ui
from .tabs.settings import _on_tab_changed as _settings__on_tab_changed
from .tabs.settings import _on_settings_tab_changed as _settings__on_settings_tab_changed
from .tabs.settings import _on_toast_duration_changed as _settings__on_toast_duration_changed
from .tabs.settings import _on_snapshot_policy_changed as _settings__on_snapshot_policy_changed
from .tabs.settings import _on_snapshot_manager_changed as _settings__on_snapshot_manager_changed
from .tabs.settings import _on_restore_overwrite_changed as _settings__on_restore_overwrite_changed
from .tabs.settings import _selected_snapshot_manager as _settings__selected_snapshot_manager
from .tabs.settings import _create_snapshot_now as _settings__create_snapshot_now
from .tabs.settings import _open_trash_folder as _settings__open_trash_folder
from .tabs.settings import _open_journal_folder as _settings__open_journal_folder
from .tabs.settings import _clear_journal as _settings__clear_journal
from .tabs.settings import _on_reduce_motion_changed as _settings__on_reduce_motion_changed
from .tabs.settings import _on_text_scale_changed as _settings__on_text_scale_changed
from .tabs.settings import _on_language_changed as _settings__on_language_changed
from .tabs.settings import _show_restart_notice as _settings__show_restart_notice
from .tabs.settings import _restart_to_apply_language as _settings__restart_to_apply_language
from .tabs.settings import _apply_remembered_tab as _settings__apply_remembered_tab
from .tabs.settings import _wire_gui_settings as _settings__wire_gui_settings
from .tabs.settings import _wire_window_state as _settings__wire_window_state
from .tabs.settings import _save_window_state as _settings__save_window_state
from .tabs.settings import _on_remember_window as _settings__on_remember_window
from .widgets.menus import _add_path_menu as _menus__add_path_menu
from .widgets.menus import _show_path_menu as _menus__show_path_menu
from .widgets.menus import _open_in_file_manager as _menus__open_in_file_manager
from .widgets.output import _build_output_panel as _output__build_output_panel
from .widgets.output import _append as _output__append
from .widgets.output import _append_main as _output__append_main
from .widgets.output import _append_output as _output__append_output
from .widgets.output import _scroll_output_end as _output__scroll_output_end
from .widgets.output import _toast as _output__toast
from .widgets.output import _show_banner as _output__show_banner
from .widgets.output import _show_banner_main as _output__show_banner_main
from .widgets.output import _hide_banner as _output__hide_banner
from .widgets.output import _scrolled_page as _output__scrolled_page
from .widgets.output import _update_empty_state as _output__update_empty_state
from .widgets.output import _empty_state as _output__empty_state
from .widgets.output import _set_progress as _output__set_progress
from .icons import _set_button_icon as _icons__set_button_icon
from .icons import _icon_image_for as _icons__icon_image_for
from .icons import _set_image_icon as _icons__set_image_icon
from .icons import _resolve_package_icon as _icons__resolve_package_icon
from .icons import _set_expander_arrow as _icons__set_expander_arrow
from .icons import _resolve_distro_icon as _icons__resolve_distro_icon
from .icons import _is_supported_image_file as _gui_icons__is_supported_image_file
from .icons import _texture_from_file_at_scale as _gui_icons__texture_from_file_at_scale
from .icons import install_icons as _gui_icons_install_icons
from .icons import install_wm_class as _gui_icons_install_wm_class
from .themes import _clean_theme_name as _theme_helpers__clean_theme_name
from .themes import _is_concrete_value as _theme_helpers__is_concrete_value
from .themes import _concrete_color_value as _theme_helpers__concrete_color_value
from .themes import _named_color_defines as _theme_helpers__named_color_defines
from .themes import _coerce_text_scale as _theme_helpers__coerce_text_scale
from .themes import _is_system_theme as _theme_helpers__is_system_theme
from .themes import _extract_css_var as _theme_helpers__extract_css_var
from .themes import _parse_color as _theme_helpers__parse_color
from .themes import _parse_accent as _theme_helpers__parse_accent
from .themes import _luminance as _theme_helpers__luminance
from .themes import _contrast_ratio as _theme_helpers__contrast_ratio
from .themes import _theme_search_paths as _themes__theme_search_paths
from .themes import _theme_names as _themes__theme_names
from .themes import _available_theme_names as _themes__available_theme_names
from .themes import _available_themes as _themes__available_themes
from .themes import _resolve_theme_css as _themes__resolve_theme_css
from .themes import _validate_theme_css as _themes__validate_theme_css
from .themes import _theme_contrast_ratio as _themes__theme_contrast_ratio
from .themes import _theme_contrast_warning as _themes__theme_contrast_warning
from .themes import COMPACT_ACTION_CSS as _THEMES_COMPACT_ACTION_CSS
from .themes import _apply_accessibility as _themes__apply_accessibility
from .themes import _apply_compact_action_css as _themes__apply_compact_action_css
from .themes import _apply_theme as _themes__apply_theme
from .tabs.settings import _filter_settings as _settings__filter_settings
from .tabs.settings import _settings_widget_text as _settings__settings_widget_text
from .tabs.settings import _add_settings_subtab as _settings__add_settings_subtab
from .tabs.settings import _build_preferences_pages as _settings__build_preferences_pages
from .tabs.settings import _build_kofi_button as _settings__build_kofi_button
from .tabs.settings import _open_kofi as _settings__open_kofi
from .tabs.settings import _open_link as _settings__open_link
from .tabs.settings import _open_paths_or_notify as _settings__open_paths_or_notify
from .tabs.settings import _open_preferences as _settings__open_preferences
from .tabs.settings import _build_settings_page as _settings__build_settings_page
from .tabs.settings import _build_system_info_group as _settings__build_system_info_group
from .tabs.settings import _build_system_info_page as _settings__build_system_info_page
from .tabs.settings import _build_mtp_group as _settings__build_mtp_group
from .tabs.settings import _apply_mtp as _settings__apply_mtp
from .tabs.settings import _refresh_mtp_curl as _settings__refresh_mtp_curl
from .tabs.settings import _copy_curl_example as _settings__copy_curl_example
from .tabs.settings import _on_mtp_user_changed as _settings__on_mtp_user_changed
from .tabs.settings import _on_mtp_password as _settings__on_mtp_password
from .tabs.settings import _set_mtp_status as _settings__set_mtp_status
from .tabs.settings import _set_mtp_switch as _settings__set_mtp_switch
from .tabs.settings import _clear_mtp_toggling as _settings__clear_mtp_toggling
from .tabs.settings import _on_mtp_toggle as _settings__on_mtp_toggle
from .tabs.settings import _on_mtp_port_changed as _settings__on_mtp_port_changed
from .tabs.settings import _start_mtp_watchdog as _settings__start_mtp_watchdog
from .tabs.settings import _stop_mtp_watchdog as _settings__stop_mtp_watchdog
from .tabs.recovery import TERMINAL_RECOVERY_STATES as _recovery__TERMINAL_RECOVERY_STATES
from .tabs.recovery import _RECOVERABLE_STATES as _recovery__RECOVERABLE_STATES
from .tabs.recovery import _build_recovery_page as _recovery__build_recovery_page
from .tabs.recovery import _entry_item_from_journal as _recovery__entry_item_from_journal
from .tabs.recovery import _path_item_from_info as _recovery__path_item_from_info
from .tabs.recovery import _refresh_recovery as _recovery__refresh_recovery
from .tabs.recovery import _recovery_filter_func as _recovery__recovery_filter_func
from .tabs.recovery import _recovery_cb_setup as _recovery__recovery_cb_setup
from .tabs.recovery import _recovery_cb_bind as _recovery__recovery_cb_bind
from .tabs.recovery import _on_recovery_refresh as _recovery__on_recovery_refresh
from .tabs.recovery import _restorable as _recovery__restorable
from .tabs.recovery import _is_user_path as _recovery__is_user_path
from .tabs.recovery import _restore_overwrite_policy as _recovery__restore_overwrite_policy
from .tabs.recovery import _restore_replace_policy as _recovery__restore_replace_policy
from .tabs.recovery import _restore_paths_for_entry as _recovery__restore_paths_for_entry
from .tabs.recovery import _restore_entry as _recovery__restore_entry
from .tabs.recovery import _on_recovery_restore_selected as _recovery__on_recovery_restore_selected
from .tabs.recovery import _confirm_restore as _recovery__confirm_restore
from .tabs.recovery import _restore_async as _recovery__restore_async
from .tabs.recovery import _on_recovery_cancel as _recovery__on_recovery_cancel
from .tabs.recovery import _on_recovery_filter_changed as _recovery__on_recovery_filter_changed
from .tabs.recovery import _update_recovery_capability as _recovery__update_recovery_capability
from .tabs.recovery import _apply_recovery_sensitivity as _recovery__apply_recovery_sensitivity
from .tabs.recovery import _on_recovery_entry_selected as _recovery__on_recovery_entry_selected
from .tabs.recovery import _recovery_entry_key as _recovery__recovery_entry_key
from .tabs.recovery import _recovery_mode_label as _recovery__recovery_mode_label
from .tabs.recovery import _recovery_status_label as _recovery__recovery_status_label
from .tabs.recovery import _recovery_package_label as _recovery__recovery_package_label
from .tabs.recovery import _recovery_entry_selectable as _recovery__recovery_entry_selectable
from .tabs.recovery import _recovery_restore_index as _recovery__recovery_restore_index
from .tabs.recovery import _entry_is_visible as _recovery__entry_is_visible
from .tabs.recovery import _recovery_status_text as _recovery__recovery_status_text
from .tabs.recovery import _recovery_entry_cb_setup as _recovery__recovery_entry_cb_setup
from .tabs.recovery import _recovery_entry_cb_bind as _recovery__recovery_entry_cb_bind
from .tabs.recovery import _recovery_entry_cb_unbind as _recovery__recovery_entry_cb_unbind
from .tabs.recovery import _on_recovery_entry_selected_changed as _recovery__on_recovery_entry_selected_changed
from .tabs.recovery import _recovery_fill_entry_paths as _recovery__recovery_fill_entry_paths
from .tabs.recovery import _recovery_status_cb_setup as _recovery__recovery_status_cb_setup
from .tabs.recovery import _recovery_status_cb_bind as _recovery__recovery_status_cb_bind
from .tabs.recovery import _recovery_cb_unbind as _recovery__recovery_cb_unbind
from .tabs.recovery import _on_recovery_entry_toggled as _recovery__on_recovery_entry_toggled
from .tabs.recovery import _recovery_any_selected as _recovery__recovery_any_selected
from .tabs.recovery import _recovery_visible_entries as _recovery__recovery_visible_entries
from .tabs.recovery import _recovery_select_all as _recovery__recovery_select_all
from .tabs.recovery import _recovery_select_toggle as _recovery__recovery_select_toggle
from .tabs.recovery import _recovery_update_select_button as _recovery__recovery_update_select_button
from .tabs.recovery import _rebuild_recovery_paths as _recovery__rebuild_recovery_paths
from .tabs.recovery import _recovery_checked_entries as _recovery__recovery_checked_entries
from .tabs.recovery import _recovery_checked_paths as _recovery__recovery_checked_paths
from .tabs.recovery import _restore_checked as _recovery__restore_checked
from .tabs.updates import _build_update_banner as _updates__build_update_banner
from .tabs.updates import _build_updates_group as _updates__build_updates_group
from .tabs.updates import _format_checked_at as _updates__format_checked_at
from .tabs.updates import _update_plan_for_result as _updates__update_plan_for_result
from .tabs.updates import _update_expected_native_path as _updates__update_expected_native_path
from .tabs.updates import _refresh_updates_ui as _updates__refresh_updates_ui
from .tabs.updates import _on_check_updates_toggled as _updates__on_check_updates_toggled
from .tabs.updates import _on_check_updates_clicked as _updates__on_check_updates_clicked
from .tabs.updates import _start_update_check as _updates__start_update_check
from .tabs.updates import _on_update_check_finished as _updates__on_update_check_finished
from .tabs.updates import _show_update_banner as _updates__show_update_banner
from .tabs.updates import _on_update_banner_view as _updates__on_update_banner_view
from .tabs.updates import _on_update_banner_dismiss as _updates__on_update_banner_dismiss
from .tabs.updates import _schedule_startup_update_check as _updates__schedule_startup_update_check
from .tabs.updates import _on_view_release_clicked as _updates__on_view_release_clicked
from .tabs.updates import _on_download_update_clicked as _updates__on_download_update_clicked
from .tabs.updates import _start_update_download as _updates__start_update_download
from .tabs.updates import _on_update_download_progress as _updates__on_update_download_progress
from .tabs.updates import _on_cancel_update_download as _updates__on_cancel_update_download
from .tabs.updates import _on_update_download_finished as _updates__on_update_download_finished
from .tabs.updates import _copy_to_clipboard as _updates__copy_to_clipboard
from .tabs.updates import _on_copy_update_command_clicked as _updates__on_copy_update_command_clicked
from .tabs.updates import _on_open_update_folder_clicked as _updates__on_open_update_folder_clicked
from .tabs.updates import _on_restart_after_update_clicked as _updates__on_restart_after_update_clicked

# Rebound recovery functions resolve these through the legacy namespace.
globals()["TERMINAL_RECOVERY_STATES"] = _recovery__TERMINAL_RECOVERY_STATES
globals()["_RECOVERABLE_STATES"] = _recovery__RECOVERABLE_STATES
from .tabs.leftovers import _build_leftovers_page as _leftovers__build_leftovers_page
from .tabs.leftovers import _setup_leftovers_list as _leftovers__setup_leftovers_list
from .tabs.leftovers import _leftovers_filter_func as _leftovers__leftovers_filter_func
from .tabs.leftovers import _leftovers_filter_changed as _leftovers__leftovers_filter_changed
from .tabs.leftovers import _leftovers_cb_setup as _leftovers__leftovers_cb_setup
from .tabs.leftovers import _leftovers_cb_bind as _leftovers__leftovers_cb_bind
from .tabs.leftovers import _leftovers_cb_unbind as _leftovers__leftovers_cb_unbind
from .tabs.leftovers import _leftovers_text_setup as _leftovers__leftovers_text_setup
from .tabs.leftovers import _leftovers_text_bind as _leftovers__leftovers_text_bind
from .tabs.leftovers import _leftovers_toggle as _leftovers__leftovers_toggle
from .tabs.leftovers import _leftovers_select_all as _leftovers__leftovers_select_all
from .tabs.leftovers import _leftovers_select_toggle as _leftovers__leftovers_select_toggle
from .tabs.leftovers import _leftovers_any_selected as _leftovers__leftovers_any_selected
from .tabs.leftovers import _leftovers_update_select_button as _leftovers__leftovers_update_select_button
from .tabs.leftovers import _on_leftovers_scan as _leftovers__on_leftovers_scan
from .tabs.leftovers import _start_leftovers_scan as _leftovers__start_leftovers_scan
from .tabs.leftovers import _leftovers_populate as _leftovers__leftovers_populate
from .tabs.leftovers import _clear_leftovers_results as _leftovers__clear_leftovers_results
from .tabs.leftovers import _on_leftovers_add_selected as _leftovers__on_leftovers_add_selected
from .tabs.appimages import _build_appimage_page as _appimage__build_appimage_page
from .tabs.appimages import _setup_appimage_list as _appimage__setup_appimage_list
from .tabs.appimages import _appimage_setup as _appimage__appimage_setup
from .tabs.appimages import _appimage_bind as _appimage__appimage_bind
from .tabs.appimages import _appimage_cb_setup as _appimage__appimage_cb_setup
from .tabs.appimages import _appimage_cb_bind as _appimage__appimage_cb_bind
from .tabs.appimages import _appimage_cb_unbind as _appimage__appimage_cb_unbind
from .tabs.appimages import _appimage_name_setup as _appimage__appimage_name_setup
from .tabs.appimages import _appimage_name_bind as _appimage__appimage_name_bind
from .tabs.appimages import _appimage_text_setup as _appimage__appimage_text_setup
from .tabs.appimages import _appimage_text_bind as _appimage__appimage_text_bind
from .tabs.appimages import _appimage_filter_func as _appimage__appimage_filter_func
from .tabs.appimages import _appimage_filter_changed as _appimage__appimage_filter_changed
from .tabs.appimages import _appimage_toggle as _appimage__appimage_toggle
from .tabs.appimages import _appimage_select_all as _appimage__appimage_select_all
from .tabs.appimages import _appimage_select_toggle as _appimage__appimage_select_toggle
from .tabs.appimages import _appimage_any_selected as _appimage__appimage_any_selected
from .tabs.appimages import _appimage_update_select_button as _appimage__appimage_update_select_button
from .tabs.appimages import _on_appimage_scan as _appimage__on_appimage_scan
from .tabs.appimages import _appimage_populate as _appimage__appimage_populate
from .tabs.appimages import _on_appimage_add_selected as _appimage__on_appimage_add_selected
from .tabs.appimages import _clear_appimage_results as _appimage__clear_appimage_results
from .tabs.installed import _build_installed_page as _installed__build_installed_page
from .tabs.installed import _setup_installed_list as _installed__setup_installed_list
from .tabs.installed import _installed_filter_func as _installed__installed_filter_func
from .tabs.installed import _installed_filter_changed as _installed__installed_filter_changed
from .tabs.installed import _installed_setup as _installed__installed_setup
from .tabs.installed import _installed_text_setup as _installed__installed_text_setup
from .tabs.installed import _installed_name_setup as _installed__installed_name_setup
from .tabs.installed import _installed_name_bind as _installed__installed_name_bind
from .tabs.installed import _installed_text_bind as _installed__installed_text_bind
from .tabs.installed import _installed_reason_key as _installed__installed_reason_key
from .tabs.installed import _reason_label as _installed__reason_label
from .tabs.installed import _reason_modes as _installed__reason_modes
from .tabs.installed import _reason_order_key as _installed__reason_order_key
from .tabs.installed import _installed_reason_cmp as _installed__installed_reason_cmp
from .tabs.installed import _installed_group_key as _installed__installed_group_key
from .tabs.installed import _group_label as _installed__group_label
from .tabs.installed import _group_modes as _installed__group_modes
from .tabs.installed import _group_order_key as _installed__group_order_key
from .tabs.installed import _installed_group_cmp as _installed__installed_group_cmp
from .tabs.installed import _cycle_reason_group as _installed__cycle_reason_group
from .tabs.installed import _installed_orphan_bind as _installed__installed_orphan_bind
from .tabs.installed import _installed_cb_setup as _installed__installed_cb_setup
from .tabs.installed import _installed_cb_bind as _installed__installed_cb_bind
from .tabs.installed import _installed_cb_unbind as _installed__installed_cb_unbind
from .tabs.installed import _installed_toggle as _installed__installed_toggle
from .tabs.installed import _installed_select_all as _installed__installed_select_all
from .tabs.installed import _installed_select_toggle as _installed__installed_select_toggle
from .tabs.installed import _installed_any_selected as _installed__installed_any_selected
from .tabs.installed import _installed_update_select_button as _installed__installed_update_select_button
from .tabs.installed import _on_installed_scan as _installed__on_installed_scan
from .tabs.installed import _installed_populate as _installed__installed_populate
from .tabs.installed import _on_installed_add_selected as _installed__on_installed_add_selected
from .tabs.purge import _build_purge_page as _purge__build_purge_page
from .tabs.purge import _setup_purge_list as _purge__setup_purge_list
from .tabs.purge import _tree_create_children as _purge__tree_create_children
from .tabs.purge import _rebuild_purge_tree as _purge__rebuild_purge_tree
from .tabs.purge import _schedule_purge_rebuild as _purge__schedule_purge_rebuild
from .tabs.purge import _rebuild_purge_tree_scheduled as _purge__rebuild_purge_tree_scheduled
from .tabs.purge import _purge_setup as _purge__purge_setup
from .tabs.purge import _purge_bind as _purge__purge_bind
from .tabs.purge import _set_purge_row_icon as _purge__set_purge_row_icon
from .tabs.purge import _purge_row_icon as _purge__purge_row_icon
from .tabs.purge import _purge_unbind as _purge__purge_unbind
from .tabs.purge import _purge_group_selected as _purge__purge_group_selected
from .tabs.purge import _group_selected_size as _purge__group_selected_size
from .tabs.purge import _purge_group_header as _purge__purge_group_header
from .tabs.purge import _purge_toggle as _purge__purge_toggle
from .tabs.purge import _purge_complete_message as _purge__purge_complete_message
from .tabs.purge import _purge_clear_deleted as _purge__purge_clear_deleted
from .tabs.purge import _purge_select_all as _purge__purge_select_all
from .tabs.purge import _purge_select_toggle as _purge__purge_select_toggle
from .tabs.purge import _purge_any_selected as _purge__purge_any_selected
from .tabs.purge import _purge_update_select_button as _purge__purge_update_select_button
from .tabs.purge import _purge_package_item as _purge__purge_package_item
from .tabs.purge import _purge_populate as _purge__purge_populate
from .tabs.purge import _package_exists as _purge__package_exists
from .tabs.purge import _on_purge_scan as _purge__on_purge_scan
from .tabs.purge import _start_purge_scan as _purge__start_purge_scan
from .tabs.purge import _auto_scan_purge as _purge__auto_scan_purge
from .tabs.purge import _flatpak_installed as _purge__flatpak_installed
from .tabs.purge import _clear_flatpak_cache as _purge__clear_flatpak_cache
from .tabs.purge import _selected_purge_items as _purge__selected_purge_items
from .tabs.purge import _selected_purge_pkgs_kinds as _purge__selected_purge_pkgs_kinds
from .tabs.purge import _ordered_remove_pkgs as _purge__ordered_remove_pkgs
from .tabs.purge import _purge_options as _purge__purge_options
from .tabs.purge import _on_purge_delete_selected as _purge__on_purge_delete_selected
from .tabs.purge import _confirm_delete as _purge__confirm_delete
from .tabs.purge import _start_purge_delete as _purge__start_purge_delete
from .helpers import _mib_label as _helpers_mib_label
from .helpers import _open_first_existing as _helpers_open_first_existing
from .helpers import _open_uri as _helpers_open_uri
from .helpers import _parse_size_bytes as _helpers_parse_size_bytes
from .helpers import _purge_tree_obj as _helpers_purge_tree_obj


THEME_SYSTEM = "system"
THEME_SYSTEM_LABEL = ui_text.AUTO_SYSTEM_LABEL

_UNSET = object()
_REMOTE_URL_RE = re.compile(r"url\(\s*['\"]?(https?:|//|data:|file:|ftp:)", re.IGNORECASE)


_THEME_EMOJI_RE = re.compile(
    "[\U0001f000-\U0001faff\U00002600-\U000027bf\U0001f1e6-\U0001f1ff\ufe0f\u200d\u2190-\u21ff\u2b00-\u2bff]+"
)


_SIZE_RE = re.compile(r"^([0-9]+(?:\.[0-9]+)?)\s*(B|KiB|MiB|GiB|TiB)(\+)?$", re.IGNORECASE)
_SIZE_TO_MIB = {
    "b": 1.0 / (1024.0 * 1024.0),
    "kib": 1.0 / 1024.0,
    "mib": 1.0,
    "gib": 1024.0,
    "tib": 1024.0 * 1024.0,
}


_mib_label = rebind(_helpers_mib_label, globals())




_clean_theme_name = rebind(_theme_helpers__clean_theme_name, globals())




# Map CSS custom properties -> GTK/libadwaita named colors (@define-color).
NAMED_COLOR_MAP = [
    ("--window-bg-color", "window_bg_color"),
    ("--window-fg-color", "window_fg_color"),
    ("--view-bg-color", "view_bg_color"),
    ("--view-fg-color", "view_fg_color"),
    ("--headerbar-bg-color", "headerbar_bg_color"),
    ("--headerbar-fg-color", "headerbar_fg_color"),
    ("--headerbar-backdrop-color", "headerbar_backdrop_color"),
    ("--headerbar-border-color", "headerbar_border_color"),
    ("--popover-bg-color", "popover_bg_color"),
    ("--popover-fg-color", "popover_fg_color"),
    ("--dialog-bg-color", "dialog_bg_color"),
    ("--dialog-fg-color", "dialog_fg_color"),
    ("--card-bg-color", "card_bg_color"),
    ("--card-fg-color", "card_fg_color"),
    ("--sidebar-bg-color", "sidebar_bg_color"),
    ("--sidebar-fg-color", "sidebar_fg_color"),
    ("--sidebar-backdrop-color", "sidebar_backdrop_color"),
    ("--sidebar-border-color", "sidebar_border_color"),
    ("--secondary-sidebar-bg-color", "secondary_sidebar_bg_color"),
    ("--secondary-sidebar-fg-color", "secondary_sidebar_fg_color"),
    ("--secondary-sidebar-backdrop-color", "secondary_sidebar_backdrop_color"),
    ("--secondary-sidebar-border-color", "secondary_sidebar_border_color"),
    ("--accent-bg-color", "accent_bg_color"),
    ("--accent-color", "accent_color"),
    ("--accent-fg-color", "accent_fg_color"),
    ("--destructive-bg-color", "destructive_bg_color"),
    ("--destructive-color", "destructive_color"),
    ("--destructive-fg-color", "destructive_fg_color"),
    ("--success-bg-color", "success_bg_color"),
    ("--success-color", "success_color"),
    ("--success-fg-color", "success_fg_color"),
    ("--warning-bg-color", "warning_bg_color"),
    ("--warning-color", "warning_color"),
    ("--warning-fg-color", "warning_fg_color"),
    ("--error-bg-color", "error_bg_color"),
    ("--error-color", "error_color"),
    ("--error-fg-color", "error_fg_color"),
    ("--active-toggle-bg-color", "active_toggle_bg_color"),
    ("--active-toggle-fg-color", "active_toggle_fg_color"),
]


_is_concrete_value = rebind(_theme_helpers__is_concrete_value, globals())




_concrete_color_value = rebind(_theme_helpers__concrete_color_value, globals())




# libadwaita accent named colors handled separately (with accent fallback).
_ACCENT_NAMES = {"accent_bg_color", "accent_color", "accent_fg_color"}


_named_color_defines = rebind(_theme_helpers__named_color_defines, globals())




TEXT_SCALE_SYSTEM_LABEL = ui_text.AUTO_SYSTEM_LABEL
TEXT_SCALE_VALUES = (100, 110, 125, 150)


_coerce_text_scale = rebind(_theme_helpers__coerce_text_scale, globals())




_is_system_theme = rebind(_theme_helpers__is_system_theme, globals())




_extract_css_var = rebind(_theme_helpers__extract_css_var, globals())




_parse_color = rebind(_theme_helpers__parse_color, globals())




_parse_accent = rebind(_theme_helpers__parse_accent, globals())




_luminance = rebind(_theme_helpers__luminance, globals())




_contrast_ratio = rebind(_theme_helpers__contrast_ratio, globals())




PROJECT_ROOT = Path(__file__).resolve().parents[2]
ICON_DIR = Path(__file__).resolve().parents[1] / "data" / "icons"

# per-package icon resolution cache (key -> resolved name/path or None)
_ICON_RESOLVE_CACHE: dict = {}


_is_supported_image_file = rebind(_gui_icons__is_supported_image_file, globals())




_texture_from_file_at_scale = rebind(_gui_icons__texture_from_file_at_scale, globals())




from .. import i18n
from ..i18n import _
from .. import icons as app_icons
from .. import pkg_icons

PKG_ICON_SIZE = 24

WM_CLASS = app_icons.WM_CLASS
APP_ID = app_icons.APP_ID
ICON_NAME = app_icons.ICON_NAME

PACKAGE_GITHUB_URL = "https://github.com/CutTheMike/package-purger"


install_icons = rebind(_gui_icons_install_icons, globals())


install_wm_class = rebind(_gui_icons_install_wm_class, globals())


from .app import PackagePurgerApp




_purge_tree_obj = rebind(_helpers_purge_tree_obj, globals())




# human size -> bytes (pacman "1.23 MiB"; paths.format_size "X.X KiB[+]"; ...)
_SIZE_UNITS = {
    "B": 1,
    "KIB": 1024,
    "MIB": 1024**2,
    "GIB": 1024**3,
    "TIB": 1024**4,
    "KB": 1000,
    "MB": 1000**2,
    "GB": 1000**3,
    "TB": 1000**4,
    "K": 1024,
    "M": 1024**2,
    "G": 1024**3,
    "T": 1024**4,
}


_parse_size_bytes = rebind(_helpers_parse_size_bytes, globals())




# ---------- GObject items ----------

from gi.repository import GObject


from .widgets import (
    AppImageRowItem,
    InstalledRowItem,
    LeftoverRowItem,
    PurgeGroup,
    PurgeRowItem,
    RecoveryEntryItem,
    RecoveryPathItem,
)
from .widgets.buttons import settings_action_button as _widgets__settings_action_button

settings_action_button = _widgets__settings_action_button
















_ABOUT_HEADER_CSS = """
.no-box .boxed-list,
.no-box .boxed-list > row,
.no-box list,
.no-box list > row {
  background: transparent;
  border: none;
  box-shadow: none;
}
.no-box .boxed-list > row,
.no-box list > row {
  padding: 0;
  margin: 0;
}
"""


def _apply_about_header_css() -> None:
    """Render no-box groups (About logo / support) without a boxed card."""
    try:
        display = Gdk.Display.get_default()
        if display is None:
            return
        provider = Gtk.CssProvider()
        provider.load_from_string(_ABOUT_HEADER_CSS)
        Gtk.StyleContext.add_provider_for_display(display, provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
    except Exception as _exc:
        get_logger(__name__).debug("%s: %s", "_apply_about_header_css", _exc)
def _asset_path(name: str):
    """Find a bundled asset (packaged data first, then repo assets)."""
    return app_icons.asset_path(name)


_open_uri = rebind(_helpers_open_uri, globals())




_open_first_existing = rebind(_helpers_open_first_existing, globals())




class PackagePurgerWindow(Adw.ApplicationWindow):
    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        try:
            self.gui_settings = app_config.gui_settings()
        except Exception:
            self.gui_settings = dict(app_config.DEFAULT_GUI_SETTINGS)
        try:
            i18n.init(self.gui_settings.get("language", "auto"))
            Gtk.Widget.set_default_direction(
                Gtk.TextDirection.RTL if i18n.is_rtl(i18n.current_language()) else Gtk.TextDirection.LTR
            )
        except Exception as _exc:
            get_logger(__name__).debug("%s: %s", "i18n.init", _exc)
        self.set_title(_("Package Purger"))
        try:
            paths.set_extra_protected_paths(self.gui_settings.get("extra_protected_paths", []))
            paths.set_relax_systemd_units(bool(self.gui_settings.get("relax_systemd_units", False)))
        except Exception as _exc:
            get_logger(__name__).debug("%s: %s", "__init__", _exc)
        self.set_default_size(
            int(self.gui_settings.get("window_width", 1180)),
            int(self.gui_settings.get("window_height", 760)),
        )

        self.running = False
        self._rescan_pending = False
        # Stage 0 provenance: {name: {found, dependencies, size, system_crucial}}
        # plus {"leftover_source": {path: source_pkg}}; empty when flat.
        self.purge_provenance: dict = {}
        # Stage 1 grouped model built alongside flat purge_store (widget unchanged).
        self.purge_groups: list = []
        self._deep_ack = {"purge": False, "leftovers": False}
        self._stop_event = threading.Event()
        self._active_scan_btn = None
        self._output_has_content = False
        self.mtp = mtp.MTPController()
        self._mtp_toggling = False
        self.run_buttons: list[Gtk.Button] = []

        self.toast_overlay = Adw.ToastOverlay()
        self.set_content(self.toast_overlay)
        self.connect("close-request", self._on_close)

        self.banner = Adw.Banner()
        self.banner.set_title(_("Ready"))
        self.banner.set_revealed(False)
        if hasattr(self, "_build_update_banner"):
            self.update_banner_revealer = self._build_update_banner()
        # Global activity log (operation output); appended via _append/_append_main.
        self._output_buffer = Gtk.TextBuffer()
        self._output_view = None

        toolbar = Adw.ToolbarView()
        toolbar.set_vexpand(True)

        self.stack = Adw.ViewStack()
        toolbar.set_content(self.stack)

        header = Adw.HeaderBar()
        switcher = Adw.ViewSwitcher()
        switcher.set_stack(self.stack)
        switcher.set_policy(Adw.ViewSwitcherPolicy.WIDE)
        header.set_title_widget(switcher)

        menu_button = Gtk.MenuButton()
        menu_button.set_icon_name("open-menu-symbolic")
        menu = Gio.Menu()
        menu.append(_("About"), "win.preferences")
        menu_button.set_menu_model(menu)
        header.pack_start(menu_button)
        self.settings_button = menu_button

        self._pulse_id = None

        action = Gio.SimpleAction(name="preferences")
        action.connect("activate", lambda *_: self._open_preferences())
        self.add_action(action)

        toolbar.add_top_bar(header)

        self._build_purge_page()
        self._build_installed_page()
        self._build_appimage_page()
        self._build_leftovers_page()
        self._build_recovery_page()
        self._build_settings_page()

        # layout: banner + toolbar + collapsible activity log
        outer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        outer.set_vexpand(True)
        outer.append(self.banner)
        update_banner = getattr(self, "update_banner_revealer", None)
        if update_banner is not None:
            outer.append(update_banner)
        outer.append(toolbar)
        outer.append(self._build_output_panel())
        self.toast_overlay.set_child(outer)

        self.stack.connect("notify::visible-child-name", self._on_tab_changed)
        try:
            self._apply_theme()
        except Exception as _exc:
            get_logger(__name__).debug("%s: %s", "__init__", _exc)
        try:
            Adw.StyleManager.get_default().connect(
                "notify::dark",
                lambda *_: (
                    self._apply_theme()
                    if getattr(self, "gui_settings", {}).get("theme_mode", "auto") == "auto"
                    else None
                ),
            )
        except Exception as _exc:
            get_logger(__name__).debug("%s: %s", "__init__", _exc)
        self._wire_entry_shortcuts()
        self._wire_gui_settings()
        self._apply_gui_settings_to_ui()
        # P1-G2: apply trash retention once at launch, not on every settings apply.
        self._apply_trash_retention()
        self._wire_window_state()

        self.purge_store = Gio.ListStore.new(PurgeRowItem)
        self._setup_purge_list()
        self.installed_store = Gio.ListStore.new(InstalledRowItem)
        if getattr(self, "_installed_supported", True):
            self._setup_installed_list()
        else:
            if not hasattr(self, "installed_store"):
                self.installed_store = Gio.ListStore.new(InstalledRowItem)
            self.installed_filter_model = None
            self.installed_sort_model = None
        self.appimage_store = Gio.ListStore.new(AppImageRowItem)
        self._setup_appimage_list()
        self.leftovers_store = Gio.ListStore.new(LeftoverRowItem)
        self._setup_leftovers_list()
        # restore remembered tabs only after lists are built.
        try:
            self._apply_remembered_tab()
        except Exception as _exc:
            get_logger(__name__).debug("%s: %s", "__init__", _exc)
    # ---------- helpers ----------





    # Uniform per-package icon size (list rows, purge tree). Pixels; HiDPI-scaled by GTK.
    PKG_ICON_SIZE = 24
    # size inside dense tree rows
    PKG_ICON_SIZE_PURGE = 24




    def _add_switch(self, group, attr_name, title, subtitle=None, active=False):
        row = Adw.SwitchRow(title=title)
        if subtitle:
            row.set_subtitle(subtitle)
        row.set_active(active)
        setattr(self, attr_name, row)
        add = getattr(group, "add_row", None) or group.add
        add(row)
        return row

    def _split(self, text: str) -> list[str]:
        if not isinstance(text, str):
            try:
                text = text.get_text()
            except Exception:
                text = str(text)
        parts = []
        for chunk in text.replace("\n", ",").split(","):
            chunk = chunk.strip()
            if not chunk:
                continue
            # An existing path stays one token even when it contains spaces.
            candidate = Path(chunk).expanduser()
            if candidate.exists():
                parts.append(str(candidate))
                continue
            parts.extend(chunk.split())
        return parts

    def _entry_text(self, entry):
        try:
            return entry.get_text()
        except Exception:
            return entry.get_property("text")






    def _on_error(self, message):
        """Apply Notifications policy for user-visible errors."""
        settings = app_config.gui_settings()
        text = str(message)
        if settings.get("toast_on_error", True):
            self._toast(text)
        if settings.get("show_output_on_error", True):
            # The output panel was removed; the banner is the app-wide output.
            self._show_banner(text)
        return text

    def _notify_finished(self, message=None):
        """Desktop notification only when enabled and window is not focused."""
        try:
            if not app_config.gui_settings().get("notify_on_finish", True):
                return False
            if self.is_active():
                return False
            notification = Gio.Notification.new("Package Purger")
            notification.set_body(str(message) if message is not None else _("Operation finished."))
            app = self.get_application()
            if app is not None:
                app.send_notification("operation-finished", notification)
                return True
        except Exception as _exc:
            get_logger(__name__).debug("%s: %s", "_notify_finished", _exc)
        return False




    def _confirm(self, message: str, callback):
        dialog = Adw.AlertDialog(heading=_("Confirm"), body=message)
        dialog.add_response("cancel", _("Cancel"))
        dialog.add_response("confirm", _("Continue"))
        dialog.set_response_appearance("confirm", Adw.ResponseAppearance.DESTRUCTIVE)
        dialog.set_default_response("cancel")
        dialog.set_close_response("cancel")
        dialog.connect("response", lambda d, r: callback(r == "confirm"))
        dialog.present(self)

    def _deep_warning(self, callback):
        dialog = Adw.AlertDialog(
            heading=_("Deep search warning"),
            body=_("Deep search is for advanced users. It can match folders that belong "
            "to another app. Review every result before deleting."),
        )
        dialog.add_response("cancel", _("Cancel"))
        dialog.add_response("understand", _("I understand"))
        dialog.set_response_appearance("understand", Adw.ResponseAppearance.SUGGESTED)
        dialog.set_default_response("cancel")
        dialog.set_close_response("cancel")
        dialog.connect(
            "response",
            lambda d, r: callback(r == "understand"),
        )
        dialog.present(self)

    def _force_warning(self, callback):
        try:
            warn = app_config.gui_settings().get("warn_critical_packages", True)
        except Exception:
            warn = True
        if not warn:
            callback(True)
            return
        dialog = Adw.AlertDialog(
            heading=_("Force system warning"),
            body=_("Force system allows deleting critical packages. The system may stop "
            "working. Only continue if you know what you are doing."),
        )
        dialog.add_response("cancel", _("Cancel"))
        dialog.add_response("understand", _("I understand"))
        dialog.set_response_appearance("understand", Adw.ResponseAppearance.DESTRUCTIVE)
        dialog.set_default_response("cancel")
        dialog.set_close_response("cancel")
        dialog.connect(
            "response",
            lambda d, r: callback(r == "understand"),
        )
        dialog.present(self)

    def _wire_force_switch(self, row):
        def on_active(*_args):
            if getattr(self, "_loading_settings", False):
                return
            if not row.get_active():
                return

            def done(ok):
                if not ok:
                    row.set_active(False)

            self._force_warning(done)

        row.connect("notify::active", on_active)

    def _wire_deep_switch(self, row, key):
        def on_active(*_args):
            if getattr(self, "_loading_settings", False):
                return
            if not row.get_active():
                self._deep_ack[key] = False
                return
            if self._deep_ack[key]:
                return

            def done(ok):
                self._deep_ack[key] = ok
                if not ok:
                    row.set_active(False)

            self._deep_warning(done)

        row.connect("notify::active", on_active)

    def _snapshot_choice(self, callback):
        if not self._snapshot_capable():
            dialog = Adw.AlertDialog(
                heading=_("Purge files?"),
                body=_("You are about to delete files. Verify the selection before continuing.\n"
                "No backup is created automatically before deletion."),
            )
            dialog.add_response("cancel", _("Cancel"))
            dialog.add_response("delete", _("Delete"))
            dialog.set_response_appearance("delete", Adw.ResponseAppearance.DESTRUCTIVE)
            dialog.set_default_response("cancel")
            dialog.set_close_response("cancel")
            dialog.connect("response", lambda d, r: callback(r))
            dialog.present(self)
            return

        dialog = Adw.AlertDialog(
            heading=_("Backup before deleting?"),
            body=_("Create a system snapshot first? A snapshot can restore system files if something breaks."),
        )
        dialog.add_response("cancel", _("Cancel"))
        dialog.add_response("delete", _("Delete without snapshot"))
        dialog.add_response("snapshot", _("Create snapshot and delete"))
        dialog.set_response_appearance("snapshot", Adw.ResponseAppearance.SUGGESTED)
        dialog.set_response_appearance("delete", Adw.ResponseAppearance.DESTRUCTIVE)
        dialog.set_default_response("cancel")
        dialog.set_close_response("cancel")
        dialog.set_response_enabled("snapshot", True)
        dialog.connect("response", lambda d, r: callback(r))
        dialog.present(self)

    def _snapshot_capable(self) -> bool:
        """True when this system can create snapshots; app may ask for privileges."""
        try:
            cap = snapshots.snapshot_support()
        except Exception:
            return False
        return self._snapshot_capability_available(cap)

    def _snapshot_capability_available(self, cap) -> bool:
        if cap.create_would_succeed:
            return True
        if not cap.manager_available:
            return False
        if cap.fs_snapshots == "no":
            return False
        if cap.configured is False:
            return False
        # `privileged` means currently non-interactive; this app can re-collect
        # credentials and `_run_root` can escalate. Do not grey out on that alone.
        return bool(cap.snapshot_fs or cap.manager == "timeshift")

    def _snapshot_requested(self) -> bool:
        """True only when snapshot creation is both requested and available."""
        row = getattr(self, "purge_snapshot", None)
        return bool(row is not None and row.get_active() and self._snapshot_capable())

    def _apply_snapshot_sensitivity(self) -> bool:
        """Grey out snapshot-creation controls when system snapshot support is unavailable."""
        capable = self._snapshot_capable()
        for attr in (
            "purge_snapshot",
            "settings_snapshot_row",
            "settings_snapshot_policy_row",
            "settings_snapshot_manager_row",
            "settings_snapshot_button_row",
            "settings_snapshot_button",
        ):
            widget = getattr(self, attr, None)
            if widget is not None:
                widget.set_sensitive(capable)
        return capable

    def _apply_snapshot_policy(self, policy, on_continue, on_abort=None):
        """Apply snapshot_failure_policy; unknown policies fail closed."""
        if str(policy).lower() == "continue":
            on_continue()
            return "continue"
        if on_abort is not None:
            on_abort()
        return "abort"

    def _snapshot_failed(self, on_delete_without, on_abort=None):
        """Honor snapshot_failure_policy instead of always asking.

        ``abort`` (safe default) does not delete. ``continue`` retries without a
        snapshot. The retry re-collects privilege credentials; none are captured.
        """
        policy = app_config.gui_settings().get("snapshot_failure_policy", "abort")
        self._apply_snapshot_policy(policy, on_delete_without, on_abort)
        return False  # GLib idle callbacks must not repeat.

    def _confirm_threadsafe(self, message: str) -> bool:
        """Ask on the GTK main thread and block the worker until answered."""
        result = {"ok": False}
        done = threading.Event()

        def ask():
            def answer(ok):
                result["ok"] = ok
                done.set()

            self._confirm(message, answer)
            return False

        if threading.current_thread() is threading.main_thread():
            # On the main thread, pump a nested main loop instead of blocking it.
            ask()
            while not done.is_set():
                try:
                    GLib.main_iteration_do(True)
                except Exception:
                    break
            return result["ok"]
        GLib.idle_add(ask)
        done.wait(timeout=300)  # never block a worker forever
        return result["ok"]

    def _pulse_progress(self):
        if self.running:
            active_tab = self.stack.get_visible_child_name() if hasattr(self, "stack") else None
            pb = getattr(self, f"{active_tab}_progress_bar", None) if active_tab else None
            if pb is not None:
                pb.pulse()
            return True
        return False

    def _set_running(self, running: bool):
        self.running = running
        for b in self.run_buttons:
            b.set_sensitive(not running)
        if running and self._active_scan_btn is not None:
            self._active_scan_btn.set_sensitive(True)
        # Show progress on the active tab; remember it to hide on finish.
        active_tab = self.stack.get_visible_child_name() if hasattr(self, "stack") else None
        pb = getattr(self, f"{active_tab}_progress_bar", None) if active_tab else None
        if running:
            self._progress_tab = active_tab
            if pb is not None:
                pb.set_visible(True)
            if self._pulse_id is None:
                self._pulse_id = GLib.timeout_add(100, self._pulse_progress)
        else:
            # hide on the tab it was shown, not just current
            shown_tab = getattr(self, "_progress_tab", None)
            hide_targets = {active_tab, shown_tab}
            for tab in hide_targets:
                target_pb = getattr(self, f"{tab}_progress_bar", None) if tab else None
                if target_pb is not None:
                    target_pb.set_visible(False)
            self._progress_tab = None
            if self._pulse_id is not None:
                GLib.source_remove(self._pulse_id)
                self._pulse_id = None
        # global cancellation control
        cancel_btn = getattr(self, "_global_cancel_btn", None)
        if cancel_btn is not None:
            cancel_btn.set_visible(bool(running))
            cancel_btn.set_sensitive(bool(running))

    def _launch(self, target, scan_btn=None):
        self._stop_event.clear()
        self._hide_banner()
        self._active_scan_btn = scan_btn
        if scan_btn is not None:
            self._update_scan_button(scan_btn, True)
        self._set_running(True)
        threading.Thread(target=self._thread_wrapper, args=(target,), daemon=True).start()

    def _make_scan_button(self, label, handler):
        btn = Gtk.Button()
        stack = Gtk.Stack()
        stack.set_transition_type(Gtk.StackTransitionType.NONE)
        stack.add_named(Gtk.Label(label=label), "idle")
        stack.add_named(Gtk.Label(label=_("Cancel")), "cancel")
        btn.set_child(stack)
        btn.connect("clicked", lambda *_: self._on_scan_button(btn, handler))
        btn._scan_stack = stack
        btn._scan_label = label
        self._update_scan_button(btn, False)
        self.run_buttons.append(btn)
        return btn

    def _update_scan_button(self, btn, scanning: bool):
        btn._scan_stack.set_visible_child_name("cancel" if scanning else "idle")
        label = _("Cancel") if scanning else btn._scan_label
        btn.update_property([Gtk.AccessibleProperty.LABEL], [label])
        btn.remove_css_class("destructive-action" if not scanning else "suggested-action")
        btn.add_css_class("destructive-action" if scanning else "suggested-action")

    def _on_request_cancel(self, *_args):
        """Request cancellation of any running operation (checkpoint-stopped)."""
        try:
            self._stop_event.set()
        except (AttributeError, RuntimeError):
            pass
        try:
            rc = getattr(self, "_restore_cancel", None)
            if rc is not None:
                rc.set()
        except (AttributeError, RuntimeError):
            pass
        try:
            btn = getattr(self, "_global_cancel_btn", None)
            if btn is not None:
                btn.set_sensitive(False)
        except (AttributeError, RuntimeError):
            pass
        self._append(_("Stopping after the current step…\n"))
        return True

    def _on_scan_button(self, btn, handler):
        if not self.running:
            handler()
            return
        if btn is not self._active_scan_btn or self._stop_event.is_set():
            return
        self._stop_event.set()
        btn.set_sensitive(False)
        self._append(_("Stopping after the current step…\n"))

    def _thread_wrapper(self, target):
        try:
            target()
        except Exception as e:
            self._append(_("\nERROR: %(error)s\n") % {"error": e})
            self._show_banner(_("Error: %(error)s") % {"error": e})
            try:
                get_logger("gui").exception("GUI worker failed: %s", e)
            except Exception as _exc:
                get_logger(__name__).debug("%s: %s", "_thread_wrapper", _exc)
        finally:
            GLib.idle_add(self._finish)

    def _finish(self):
        if self._active_scan_btn is not None:
            self._update_scan_button(self._active_scan_btn, False)
            self._active_scan_btn = None
        self._set_running(False)
        # re-scan if items were added while a scan was running
        if getattr(self, "_rescan_pending", False):
            self._rescan_pending = False
            self._auto_scan_purge()
        return False


    def _restore_scroll_pos(self, adj, pos):
        try:
            adj.set_value(pos)
        except Exception as _exc:
            get_logger(__name__).debug("%s: %s", "_restore_scroll_pos", _exc)
        return False

    def _restore_installed_scroll(self):
        try:
            adj = self.installed_scroll.get_vadjustment()
            adj.set_value(getattr(self, "_installed_scroll_pos", adj.get_value()))
        except Exception as _exc:
            get_logger(__name__).debug("%s: %s", "_restore_installed_scroll", _exc)
        return False

    def _restore_appimage_scroll(self):
        try:
            adj = self.appimage_scroll.get_vadjustment()
            adj.set_value(getattr(self, "_appimage_scroll_pos", adj.get_value()))
        except Exception as _exc:
            get_logger(__name__).debug("%s: %s", "_restore_appimage_scroll", _exc)
        return False

    def _ask_password(self, callback):
        dialog = Adw.AlertDialog(heading=_("Authentication required"), body=_("Enter your sudo password to continue."))
        dialog.add_response("cancel", _("Cancel"))
        dialog.add_response("ok", _("Continue"))
        dialog.set_response_appearance("ok", Adw.ResponseAppearance.SUGGESTED)
        dialog.set_default_response("ok")
        dialog.set_close_response("cancel")

        entry = Gtk.PasswordEntry()
        entry.set_show_peek_icon(True)
        entry.set_property("placeholder-text", _("sudo password"))
        dialog.set_extra_child(entry)

        def on_response(dlg, response):
            pwd = entry.get_text() if response == "ok" else None
            try:
                entry.set_text("")  # do not leave sudo password in the widget
            except Exception as _exc:
                get_logger(__name__).debug("%s: %s", "on_response", _exc)
            callback(pwd)

        dialog.connect("response", on_response)
        dialog.present(self)

    def _run_privileged(self, start, dry):
        if os.geteuid() == 0 or dry:
            start(None)
        else:
            self._ask_password(lambda pwd: start(pwd) if pwd is not None else None)

    # ---------- Purge page ----------




    _rebuild_scheduled = False
































    # ---------- Installed page ----------
































    # ---------- AppImage page ----------














































    def _mtp_watchdog_tick(self):
        if self._mtp_toggling or not self.mtp_enable.get_active():
            self._stop_mtp_watchdog()
            return False
        if not self.mtp.watchdog():
            self._set_mtp_switch(False)
            self._set_mtp_status(_("Stopped: server thread exited"))
            self._stop_mtp_watchdog()
            return False
        return True

    def _on_close(self, *_args):
        if self.running:
            dialog = Adw.AlertDialog(
                heading=_("An operation is running"),
                body=_("Wait for it to finish, or cancel the scan first."),
            )
            dialog.add_response("ok", _("OK"))
            dialog.set_default_response("ok")
            dialog.set_close_response("ok")
            dialog.present(self)
            return True
        self.mtp.stop()
        return False





































    def _clear_purge_results(self, *_args):
        self.purge_store.remove_all()
        self.purge_groups = []
        self.purge_provenance = {}
        self.purge_status.set_text("")
        self._rebuild_purge_tree(set())
        self._update_empty_state("purge")
        self._purge_update_select_button()
        self._toast(_("Cleared purge results."))

    def _clear_installed_results(self, *_args):
        self.installed_store.remove_all()
        self.installed_status.set_text("")
        self._update_empty_state("installed")
        self._toast(_("Cleared installed results."))








    def _wire_entry_shortcuts(self):
        # Enter in the package-names box acts like pressing Scan.
        key = Gtk.EventControllerKey()
        key.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        key.connect("key-pressed", self._on_purge_entry_key)
        self.purge_entry.add_controller(key)
        # Also handle Adw.EntryRow's activate signal (emitted on Enter).
        self.purge_entry.connect("activate", self._on_purge_scan)

        for entry in (self.installed_search, self.appimage_search, self.leftovers_search):
            ec = Gtk.EventControllerKey()
            ec.connect("key-pressed", self._clear_search_on_escape, entry)
            entry.add_controller(ec)

        controller = Gtk.ShortcutController()
        controller.set_scope(Gtk.ShortcutScope.GLOBAL)
        controller.add_shortcut(
            Gtk.Shortcut.new(
                Gtk.ShortcutTrigger.parse_string("<Control>q"), Gtk.CallbackAction.new(self._shortcut_quit)
            )
        )
        controller.add_shortcut(
            Gtk.Shortcut.new(
                Gtk.ShortcutTrigger.parse_string("<Control>r"), Gtk.CallbackAction.new(self._shortcut_refresh)
            )
        )
        controller.add_shortcut(
            Gtk.Shortcut.new(
                Gtk.ShortcutTrigger.parse_string("<Control>f"), Gtk.CallbackAction.new(self._shortcut_find)
            )
        )
        controller.add_shortcut(
            Gtk.Shortcut.new(Gtk.ShortcutTrigger.parse_string("F5"), Gtk.CallbackAction.new(self._shortcut_refresh))
        )
        controller.add_shortcut(
            Gtk.Shortcut.new(Gtk.ShortcutTrigger.parse_string("F11"), Gtk.CallbackAction.new(self._shortcut_fullscreen))
        )
        self.add_controller(controller)

    def _on_purge_entry_key(self, controller, keyval, keycode, state):
        if keyval in (Gdk.KEY_Return, Gdk.KEY_KP_Enter):
            self._on_purge_scan()
            return True
        return False

    def _clear_search_on_escape(self, controller, keyval, keycode, state, entry):
        if keyval == Gdk.KEY_Escape:
            entry.set_text("")
            return True
        return False

    def _shortcut_quit(self, widget, args):
        self.close()
        return True

    def _shortcut_refresh(self, widget, args):
        name = self.stack.get_visible_child_name()
        if name == "purge":
            self._on_purge_scan()
        elif name == "installed":
            self._on_installed_scan()
        elif name == "appimage":
            self._on_appimage_scan()
        elif name == "leftovers":
            self._on_leftovers_scan()
        return True

    def _shortcut_find(self, widget, args):
        name = self.stack.get_visible_child_name()
        mapping = {
            "installed": getattr(self, "installed_search", None),
            "appimage": getattr(self, "appimage_search", None),
            "leftovers": getattr(self, "leftovers_search", None),
            "purge": getattr(self, "purge_entry", None),
        }
        target = mapping.get(name)
        if target is not None:
            target.grab_focus()
        return True

    def _shortcut_fullscreen(self, widget, args):
        if self.is_fullscreen():
            self.unfullscreen()
        else:
            self.fullscreen()
        return True




    KOFI_URL = "https://ko-fi.com/cut984029"






























        # Do not close Settings or About; preserve explicit windows.


































    # ---------- Self-uninstall (Settings -> About -> very end) ----------









PackagePurgerWindow._build_purge_page = rebind(_purge__build_purge_page, globals())
PackagePurgerWindow._setup_purge_list = rebind(_purge__setup_purge_list, globals())
PackagePurgerWindow._tree_create_children = rebind(_purge__tree_create_children, globals())
PackagePurgerWindow._rebuild_purge_tree = rebind(_purge__rebuild_purge_tree, globals())
PackagePurgerWindow._schedule_purge_rebuild = rebind(_purge__schedule_purge_rebuild, globals())
PackagePurgerWindow._rebuild_purge_tree_scheduled = rebind(_purge__rebuild_purge_tree_scheduled, globals())
PackagePurgerWindow._purge_setup = rebind(_purge__purge_setup, globals())
PackagePurgerWindow._purge_bind = rebind(_purge__purge_bind, globals())
PackagePurgerWindow._set_purge_row_icon = rebind(_purge__set_purge_row_icon, globals())
PackagePurgerWindow._purge_row_icon = rebind(_purge__purge_row_icon, globals())
PackagePurgerWindow._purge_unbind = rebind(_purge__purge_unbind, globals())
PackagePurgerWindow._purge_group_selected = staticmethod(rebind(_purge__purge_group_selected, globals()))
PackagePurgerWindow._group_selected_size = staticmethod(rebind(_purge__group_selected_size, globals()))
PackagePurgerWindow._purge_group_header = rebind(_purge__purge_group_header, globals())
PackagePurgerWindow._purge_toggle = rebind(_purge__purge_toggle, globals())
PackagePurgerWindow._purge_complete_message = rebind(_purge__purge_complete_message, globals())
PackagePurgerWindow._purge_clear_deleted = rebind(_purge__purge_clear_deleted, globals())
PackagePurgerWindow._purge_select_all = rebind(_purge__purge_select_all, globals())
PackagePurgerWindow._purge_select_toggle = rebind(_purge__purge_select_toggle, globals())
PackagePurgerWindow._purge_any_selected = rebind(_purge__purge_any_selected, globals())
PackagePurgerWindow._purge_update_select_button = rebind(_purge__purge_update_select_button, globals())
PackagePurgerWindow._purge_package_item = staticmethod(rebind(_purge__purge_package_item, globals()))
PackagePurgerWindow._purge_populate = rebind(_purge__purge_populate, globals())
PackagePurgerWindow._package_exists = rebind(_purge__package_exists, globals())
PackagePurgerWindow._on_purge_scan = rebind(_purge__on_purge_scan, globals())
PackagePurgerWindow._start_purge_scan = rebind(_purge__start_purge_scan, globals())
PackagePurgerWindow._auto_scan_purge = rebind(_purge__auto_scan_purge, globals())
PackagePurgerWindow._flatpak_installed = rebind(_purge__flatpak_installed, globals())
PackagePurgerWindow._clear_flatpak_cache = rebind(_purge__clear_flatpak_cache, globals())
PackagePurgerWindow._selected_purge_items = rebind(_purge__selected_purge_items, globals())
PackagePurgerWindow._selected_purge_pkgs_kinds = rebind(_purge__selected_purge_pkgs_kinds, globals())
PackagePurgerWindow._ordered_remove_pkgs = staticmethod(rebind(_purge__ordered_remove_pkgs, globals()))
PackagePurgerWindow._purge_options = rebind(_purge__purge_options, globals())
PackagePurgerWindow._on_purge_delete_selected = rebind(_purge__on_purge_delete_selected, globals())
PackagePurgerWindow._confirm_delete = rebind(_purge__confirm_delete, globals())
PackagePurgerWindow._start_purge_delete = rebind(_purge__start_purge_delete, globals())


PackagePurgerWindow._build_installed_page = rebind(_installed__build_installed_page, globals())
PackagePurgerWindow._setup_installed_list = rebind(_installed__setup_installed_list, globals())
PackagePurgerWindow._installed_filter_func = rebind(_installed__installed_filter_func, globals())
PackagePurgerWindow._installed_filter_changed = rebind(_installed__installed_filter_changed, globals())
PackagePurgerWindow._installed_setup = rebind(_installed__installed_setup, globals())
PackagePurgerWindow._installed_text_setup = rebind(_installed__installed_text_setup, globals())
PackagePurgerWindow._installed_name_setup = rebind(_installed__installed_name_setup, globals())
PackagePurgerWindow._installed_name_bind = rebind(_installed__installed_name_bind, globals())
PackagePurgerWindow._installed_text_bind = rebind(_installed__installed_text_bind, globals())
PackagePurgerWindow._installed_reason_key = rebind(_installed__installed_reason_key, globals())
PackagePurgerWindow._reason_label = rebind(_installed__reason_label, globals())
PackagePurgerWindow._reason_modes = rebind(_installed__reason_modes, globals())
PackagePurgerWindow._reason_order_key = rebind(_installed__reason_order_key, globals())
PackagePurgerWindow._installed_reason_cmp = rebind(_installed__installed_reason_cmp, globals())
PackagePurgerWindow._installed_group_key = rebind(_installed__installed_group_key, globals())
PackagePurgerWindow._group_label = rebind(_installed__group_label, globals())
PackagePurgerWindow._group_modes = rebind(_installed__group_modes, globals())
PackagePurgerWindow._group_order_key = rebind(_installed__group_order_key, globals())
PackagePurgerWindow._installed_group_cmp = rebind(_installed__installed_group_cmp, globals())
PackagePurgerWindow._cycle_reason_group = rebind(_installed__cycle_reason_group, globals())
PackagePurgerWindow._installed_orphan_bind = rebind(_installed__installed_orphan_bind, globals())
PackagePurgerWindow._installed_cb_setup = rebind(_installed__installed_cb_setup, globals())
PackagePurgerWindow._installed_cb_bind = rebind(_installed__installed_cb_bind, globals())
PackagePurgerWindow._installed_cb_unbind = rebind(_installed__installed_cb_unbind, globals())
PackagePurgerWindow._installed_toggle = rebind(_installed__installed_toggle, globals())
PackagePurgerWindow._installed_select_all = rebind(_installed__installed_select_all, globals())
PackagePurgerWindow._installed_select_toggle = rebind(_installed__installed_select_toggle, globals())
PackagePurgerWindow._installed_any_selected = rebind(_installed__installed_any_selected, globals())
PackagePurgerWindow._installed_update_select_button = rebind(_installed__installed_update_select_button, globals())
PackagePurgerWindow._on_installed_scan = rebind(_installed__on_installed_scan, globals())
PackagePurgerWindow._installed_populate = rebind(_installed__installed_populate, globals())
PackagePurgerWindow._on_installed_add_selected = rebind(_installed__on_installed_add_selected, globals())


PackagePurgerWindow._build_appimage_page = rebind(_appimage__build_appimage_page, globals())
PackagePurgerWindow._setup_appimage_list = rebind(_appimage__setup_appimage_list, globals())
PackagePurgerWindow._appimage_setup = rebind(_appimage__appimage_setup, globals())
PackagePurgerWindow._appimage_bind = rebind(_appimage__appimage_bind, globals())
PackagePurgerWindow._appimage_cb_setup = rebind(_appimage__appimage_cb_setup, globals())
PackagePurgerWindow._appimage_cb_bind = rebind(_appimage__appimage_cb_bind, globals())
PackagePurgerWindow._appimage_cb_unbind = rebind(_appimage__appimage_cb_unbind, globals())
PackagePurgerWindow._appimage_name_setup = rebind(_appimage__appimage_name_setup, globals())
PackagePurgerWindow._appimage_name_bind = rebind(_appimage__appimage_name_bind, globals())
PackagePurgerWindow._appimage_text_setup = rebind(_appimage__appimage_text_setup, globals())
PackagePurgerWindow._appimage_text_bind = rebind(_appimage__appimage_text_bind, globals())
PackagePurgerWindow._appimage_filter_func = rebind(_appimage__appimage_filter_func, globals())
PackagePurgerWindow._appimage_filter_changed = rebind(_appimage__appimage_filter_changed, globals())
PackagePurgerWindow._appimage_toggle = rebind(_appimage__appimage_toggle, globals())
PackagePurgerWindow._appimage_select_all = rebind(_appimage__appimage_select_all, globals())
PackagePurgerWindow._appimage_select_toggle = rebind(_appimage__appimage_select_toggle, globals())
PackagePurgerWindow._appimage_any_selected = rebind(_appimage__appimage_any_selected, globals())
PackagePurgerWindow._appimage_update_select_button = rebind(_appimage__appimage_update_select_button, globals())
PackagePurgerWindow._on_appimage_scan = rebind(_appimage__on_appimage_scan, globals())
PackagePurgerWindow._appimage_populate = rebind(_appimage__appimage_populate, globals())
PackagePurgerWindow._on_appimage_add_selected = rebind(_appimage__on_appimage_add_selected, globals())
PackagePurgerWindow._clear_appimage_results = rebind(_appimage__clear_appimage_results, globals())


PackagePurgerWindow._build_leftovers_page = rebind(_leftovers__build_leftovers_page, globals())
PackagePurgerWindow._setup_leftovers_list = rebind(_leftovers__setup_leftovers_list, globals())
PackagePurgerWindow._leftovers_filter_func = rebind(_leftovers__leftovers_filter_func, globals())
PackagePurgerWindow._leftovers_filter_changed = rebind(_leftovers__leftovers_filter_changed, globals())
PackagePurgerWindow._leftovers_cb_setup = rebind(_leftovers__leftovers_cb_setup, globals())
PackagePurgerWindow._leftovers_cb_bind = rebind(_leftovers__leftovers_cb_bind, globals())
PackagePurgerWindow._leftovers_cb_unbind = rebind(_leftovers__leftovers_cb_unbind, globals())
PackagePurgerWindow._leftovers_text_setup = rebind(_leftovers__leftovers_text_setup, globals())
PackagePurgerWindow._leftovers_text_bind = rebind(_leftovers__leftovers_text_bind, globals())
PackagePurgerWindow._leftovers_toggle = rebind(_leftovers__leftovers_toggle, globals())
PackagePurgerWindow._leftovers_select_all = rebind(_leftovers__leftovers_select_all, globals())
PackagePurgerWindow._leftovers_select_toggle = rebind(_leftovers__leftovers_select_toggle, globals())
PackagePurgerWindow._leftovers_any_selected = rebind(_leftovers__leftovers_any_selected, globals())
PackagePurgerWindow._leftovers_update_select_button = rebind(_leftovers__leftovers_update_select_button, globals())
PackagePurgerWindow._on_leftovers_scan = rebind(_leftovers__on_leftovers_scan, globals())
PackagePurgerWindow._start_leftovers_scan = rebind(_leftovers__start_leftovers_scan, globals())
PackagePurgerWindow._leftovers_populate = rebind(_leftovers__leftovers_populate, globals())
PackagePurgerWindow._clear_leftovers_results = rebind(_leftovers__clear_leftovers_results, globals())
PackagePurgerWindow._on_leftovers_add_selected = rebind(_leftovers__on_leftovers_add_selected, globals())


PackagePurgerWindow._build_recovery_page = rebind(_recovery__build_recovery_page, globals())
PackagePurgerWindow._entry_item_from_journal = rebind(_recovery__entry_item_from_journal, globals())
PackagePurgerWindow._path_item_from_info = rebind(_recovery__path_item_from_info, globals())
PackagePurgerWindow._refresh_recovery = rebind(_recovery__refresh_recovery, globals())
PackagePurgerWindow._recovery_filter_func = rebind(_recovery__recovery_filter_func, globals())
PackagePurgerWindow._recovery_cb_setup = rebind(_recovery__recovery_cb_setup, globals())
PackagePurgerWindow._recovery_cb_bind = rebind(_recovery__recovery_cb_bind, globals())
PackagePurgerWindow._on_recovery_refresh = rebind(_recovery__on_recovery_refresh, globals())
PackagePurgerWindow._restorable = rebind(_recovery__restorable, globals())
PackagePurgerWindow._is_user_path = rebind(_recovery__is_user_path, globals())
PackagePurgerWindow._restore_overwrite_policy = rebind(_recovery__restore_overwrite_policy, globals())
PackagePurgerWindow._restore_replace_policy = rebind(_recovery__restore_replace_policy, globals())
PackagePurgerWindow._restore_paths_for_entry = rebind(_recovery__restore_paths_for_entry, globals())
PackagePurgerWindow._restore_entry = rebind(_recovery__restore_entry, globals())
PackagePurgerWindow._on_recovery_restore_selected = rebind(_recovery__on_recovery_restore_selected, globals())
PackagePurgerWindow._confirm_restore = rebind(_recovery__confirm_restore, globals())
PackagePurgerWindow._restore_async = rebind(_recovery__restore_async, globals())
PackagePurgerWindow._on_recovery_cancel = rebind(_recovery__on_recovery_cancel, globals())
PackagePurgerWindow._on_recovery_filter_changed = rebind(_recovery__on_recovery_filter_changed, globals())
PackagePurgerWindow._update_recovery_capability = rebind(_recovery__update_recovery_capability, globals())
PackagePurgerWindow._apply_recovery_sensitivity = rebind(_recovery__apply_recovery_sensitivity, globals())
PackagePurgerWindow._on_recovery_entry_selected = rebind(_recovery__on_recovery_entry_selected, globals())
PackagePurgerWindow._recovery_entry_key = rebind(_recovery__recovery_entry_key, globals())
PackagePurgerWindow._recovery_mode_label = rebind(_recovery__recovery_mode_label, globals())
PackagePurgerWindow._recovery_status_label = rebind(_recovery__recovery_status_label, globals())
PackagePurgerWindow._recovery_package_label = rebind(_recovery__recovery_package_label, globals())
PackagePurgerWindow._recovery_entry_selectable = rebind(_recovery__recovery_entry_selectable, globals())
PackagePurgerWindow._recovery_restore_index = rebind(_recovery__recovery_restore_index, globals())
PackagePurgerWindow._entry_is_visible = rebind(_recovery__entry_is_visible, globals())
PackagePurgerWindow._recovery_status_text = rebind(_recovery__recovery_status_text, globals())
PackagePurgerWindow._recovery_entry_cb_setup = rebind(_recovery__recovery_entry_cb_setup, globals())
PackagePurgerWindow._recovery_entry_cb_bind = rebind(_recovery__recovery_entry_cb_bind, globals())
PackagePurgerWindow._recovery_entry_cb_unbind = rebind(_recovery__recovery_entry_cb_unbind, globals())
PackagePurgerWindow._on_recovery_entry_selected_changed = rebind(_recovery__on_recovery_entry_selected_changed, globals())
PackagePurgerWindow._recovery_fill_entry_paths = rebind(_recovery__recovery_fill_entry_paths, globals())
PackagePurgerWindow._recovery_status_cb_setup = rebind(_recovery__recovery_status_cb_setup, globals())
PackagePurgerWindow._recovery_status_cb_bind = rebind(_recovery__recovery_status_cb_bind, globals())
PackagePurgerWindow._recovery_cb_unbind = rebind(_recovery__recovery_cb_unbind, globals())
PackagePurgerWindow._on_recovery_entry_toggled = rebind(_recovery__on_recovery_entry_toggled, globals())
PackagePurgerWindow._recovery_any_selected = rebind(_recovery__recovery_any_selected, globals())
PackagePurgerWindow._recovery_visible_entries = rebind(_recovery__recovery_visible_entries, globals())
PackagePurgerWindow._recovery_select_all = rebind(_recovery__recovery_select_all, globals())
PackagePurgerWindow._recovery_select_toggle = rebind(_recovery__recovery_select_toggle, globals())
PackagePurgerWindow._recovery_update_select_button = rebind(_recovery__recovery_update_select_button, globals())
PackagePurgerWindow._rebuild_recovery_paths = rebind(_recovery__rebuild_recovery_paths, globals())
PackagePurgerWindow._recovery_checked_entries = rebind(_recovery__recovery_checked_entries, globals())
PackagePurgerWindow._recovery_checked_paths = rebind(_recovery__recovery_checked_paths, globals())
PackagePurgerWindow._restore_checked = rebind(_recovery__restore_checked, globals())


PackagePurgerWindow._build_settings_page = rebind(_settings__build_settings_page, globals())
PackagePurgerWindow._build_system_info_group = rebind(_settings__build_system_info_group, globals())
PackagePurgerWindow._build_system_info_page = rebind(_settings__build_system_info_page, globals())
PackagePurgerWindow._build_mtp_group = rebind(_settings__build_mtp_group, globals())
PackagePurgerWindow._apply_mtp = rebind(_settings__apply_mtp, globals())
PackagePurgerWindow._refresh_mtp_curl = rebind(_settings__refresh_mtp_curl, globals())
PackagePurgerWindow._copy_curl_example = rebind(_settings__copy_curl_example, globals())
PackagePurgerWindow._on_mtp_user_changed = rebind(_settings__on_mtp_user_changed, globals())
PackagePurgerWindow._on_mtp_password = rebind(_settings__on_mtp_password, globals())
PackagePurgerWindow._set_mtp_status = rebind(_settings__set_mtp_status, globals())
PackagePurgerWindow._set_mtp_switch = rebind(_settings__set_mtp_switch, globals())
PackagePurgerWindow._clear_mtp_toggling = rebind(_settings__clear_mtp_toggling, globals())
PackagePurgerWindow._on_mtp_toggle = rebind(_settings__on_mtp_toggle, globals())
PackagePurgerWindow._on_mtp_port_changed = rebind(_settings__on_mtp_port_changed, globals())
PackagePurgerWindow._start_mtp_watchdog = rebind(_settings__start_mtp_watchdog, globals())
PackagePurgerWindow._stop_mtp_watchdog = rebind(_settings__stop_mtp_watchdog, globals())


PackagePurgerWindow._filter_settings = rebind(_settings__filter_settings, globals())
PackagePurgerWindow._settings_widget_text = rebind(_settings__settings_widget_text, globals())
PackagePurgerWindow._add_settings_subtab = staticmethod(rebind(_settings__add_settings_subtab, globals()))
PackagePurgerWindow._build_preferences_pages = rebind(_settings__build_preferences_pages, globals())
PackagePurgerWindow._build_kofi_button = rebind(_settings__build_kofi_button, globals())
PackagePurgerWindow._open_kofi = rebind(_settings__open_kofi, globals())
PackagePurgerWindow._open_link = rebind(_settings__open_link, globals())
PackagePurgerWindow._open_paths_or_notify = rebind(_settings__open_paths_or_notify, globals())
PackagePurgerWindow._open_preferences = rebind(_settings__open_preferences, globals())


PackagePurgerWindow._theme_search_paths = rebind(_themes__theme_search_paths, globals())
PackagePurgerWindow._theme_names = rebind(_themes__theme_names, globals())
PackagePurgerWindow._available_theme_names = rebind(_themes__available_theme_names, globals())
PackagePurgerWindow._available_themes = rebind(_themes__available_themes, globals())
PackagePurgerWindow._resolve_theme_css = rebind(_themes__resolve_theme_css, globals())
PackagePurgerWindow._validate_theme_css = rebind(_themes__validate_theme_css, globals())
PackagePurgerWindow._theme_contrast_ratio = rebind(_themes__theme_contrast_ratio, globals())
PackagePurgerWindow._theme_contrast_warning = rebind(_themes__theme_contrast_warning, globals())
PackagePurgerWindow._apply_theme = rebind(_themes__apply_theme, globals())
PackagePurgerWindow._apply_accessibility = rebind(_themes__apply_accessibility, globals())
PackagePurgerWindow._apply_compact_action_css = rebind(_themes__apply_compact_action_css, globals())
COMPACT_ACTION_CSS = _THEMES_COMPACT_ACTION_CSS


PackagePurgerWindow._set_button_icon = rebind(_icons__set_button_icon, globals())
PackagePurgerWindow._icon_image_for = rebind(_icons__icon_image_for, globals())
PackagePurgerWindow._set_image_icon = rebind(_icons__set_image_icon, globals())
PackagePurgerWindow._resolve_package_icon = rebind(_icons__resolve_package_icon, globals())
PackagePurgerWindow._set_expander_arrow = rebind(_icons__set_expander_arrow, globals())
PackagePurgerWindow._resolve_distro_icon = rebind(_icons__resolve_distro_icon, globals())


PackagePurgerWindow._build_output_panel = rebind(_output__build_output_panel, globals())
PackagePurgerWindow._append = rebind(_output__append, globals())
PackagePurgerWindow._append_main = rebind(_output__append_main, globals())
PackagePurgerWindow._append_output = rebind(_output__append_output, globals())
PackagePurgerWindow._scroll_output_end = rebind(_output__scroll_output_end, globals())
PackagePurgerWindow._toast = rebind(_output__toast, globals())
PackagePurgerWindow._show_banner = rebind(_output__show_banner, globals())
PackagePurgerWindow._show_banner_main = rebind(_output__show_banner_main, globals())
PackagePurgerWindow._hide_banner = rebind(_output__hide_banner, globals())
PackagePurgerWindow._scrolled_page = rebind(_output__scrolled_page, globals())
PackagePurgerWindow._update_empty_state = rebind(_output__update_empty_state, globals())
PackagePurgerWindow._empty_state = rebind(_output__empty_state, globals())
PackagePurgerWindow._set_progress = rebind(_output__set_progress, globals())
PackagePurgerWindow._update_progress = PackagePurgerWindow._set_progress
PackagePurgerWindow._set_progress_bar = PackagePurgerWindow._set_progress


PackagePurgerWindow._add_path_menu = rebind(_menus__add_path_menu, globals())
PackagePurgerWindow._show_path_menu = rebind(_menus__show_path_menu, globals())
PackagePurgerWindow._open_in_file_manager = rebind(_menus__open_in_file_manager, globals())


for _app_method_name in ("__init__", "_on_startup", "on_activate"):
    _app_method = PackagePurgerApp.__dict__[_app_method_name]
    setattr(PackagePurgerApp, _app_method_name, rebind(_app_method, globals()))


PackagePurgerWindow._save_gui_setting = rebind(_settings__save_gui_setting, globals())
PackagePurgerWindow._user_protected_paths = rebind(_settings__user_protected_paths, globals())
PackagePurgerWindow._sync_extra_protected_paths = rebind(_settings__sync_extra_protected_paths, globals())
PackagePurgerWindow._sync_relax_systemd = rebind(_settings__sync_relax_systemd, globals())
PackagePurgerWindow._apply_relax_systemd = rebind(_settings__apply_relax_systemd, globals())
PackagePurgerWindow._on_relax_systemd_toggled = rebind(_settings__on_relax_systemd_toggled, globals())
PackagePurgerWindow._apply_extra_protected_paths = rebind(_settings__apply_extra_protected_paths, globals())
PackagePurgerWindow._add_user_protected_path = rebind(_settings__add_user_protected_path, globals())
PackagePurgerWindow._remove_user_protected_path = rebind(_settings__remove_user_protected_path, globals())
PackagePurgerWindow._refresh_user_protected_rows = rebind(_settings__refresh_user_protected_rows, globals())
PackagePurgerWindow._browse_protected_path = rebind(_settings__browse_protected_path, globals())
PackagePurgerWindow._apply_trash_retention = rebind(_settings__apply_trash_retention, globals())
PackagePurgerWindow._apply_logging = rebind(_settings__apply_logging, globals())
PackagePurgerWindow._clear_settings_container = rebind(_settings__clear_settings_container, globals())
PackagePurgerWindow._rebuild_settings_subtabs = rebind(_settings__rebuild_settings_subtabs, globals())
PackagePurgerWindow._reset_settings = rebind(_settings__reset_settings, globals())
PackagePurgerWindow._copy_diagnostics = rebind(_settings__copy_diagnostics, globals())
PackagePurgerWindow._on_log_level_changed = rebind(_settings__on_log_level_changed, globals())
PackagePurgerWindow._open_log_file = rebind(_settings__open_log_file, globals())
PackagePurgerWindow._copy_config_path = rebind(_settings__copy_config_path, globals())
PackagePurgerWindow._export_settings_payload = rebind(_settings__export_settings_payload, globals())
PackagePurgerWindow._write_settings_export = rebind(_settings__write_settings_export, globals())
PackagePurgerWindow._export_settings = rebind(_settings__export_settings, globals())
PackagePurgerWindow._read_settings_import = rebind(_settings__read_settings_import, globals())
PackagePurgerWindow._apply_settings_import = rebind(_settings__apply_settings_import, globals())
PackagePurgerWindow._import_settings = rebind(_settings__import_settings, globals())
PackagePurgerWindow._open_log_folder = rebind(_settings__open_log_folder, globals())
PackagePurgerWindow._open_config_folder = rebind(_settings__open_config_folder, globals())
PackagePurgerWindow._ = rebind(_settings__, globals())
PackagePurgerWindow._combo_row_string = rebind(_settings__combo_row_string, globals())
PackagePurgerWindow._set_combo_row_string = rebind(_settings__set_combo_row_string, globals())
PackagePurgerWindow._apply_gui_settings_to_ui = rebind(_settings__apply_gui_settings_to_ui, globals())
PackagePurgerWindow._on_tab_changed = rebind(_settings__on_tab_changed, globals())
PackagePurgerWindow._on_settings_tab_changed = rebind(_settings__on_settings_tab_changed, globals())
PackagePurgerWindow._on_toast_duration_changed = rebind(_settings__on_toast_duration_changed, globals())
PackagePurgerWindow._on_snapshot_policy_changed = rebind(_settings__on_snapshot_policy_changed, globals())
PackagePurgerWindow._on_snapshot_manager_changed = rebind(_settings__on_snapshot_manager_changed, globals())
PackagePurgerWindow._on_restore_overwrite_changed = rebind(_settings__on_restore_overwrite_changed, globals())
PackagePurgerWindow._selected_snapshot_manager = rebind(_settings__selected_snapshot_manager, globals())
PackagePurgerWindow._create_snapshot_now = rebind(_settings__create_snapshot_now, globals())
PackagePurgerWindow._open_trash_folder = rebind(_settings__open_trash_folder, globals())
PackagePurgerWindow._open_journal_folder = rebind(_settings__open_journal_folder, globals())
PackagePurgerWindow._clear_journal = rebind(_settings__clear_journal, globals())
PackagePurgerWindow._on_reduce_motion_changed = rebind(_settings__on_reduce_motion_changed, globals())
PackagePurgerWindow._on_text_scale_changed = rebind(_settings__on_text_scale_changed, globals())
PackagePurgerWindow._on_language_changed = rebind(_settings__on_language_changed, globals())
PackagePurgerWindow._show_restart_notice = rebind(_settings__show_restart_notice, globals())
PackagePurgerWindow._restart_to_apply_language = rebind(_settings__restart_to_apply_language, globals())
PackagePurgerWindow._apply_remembered_tab = rebind(_settings__apply_remembered_tab, globals())
PackagePurgerWindow._wire_gui_settings = rebind(_settings__wire_gui_settings, globals())
PackagePurgerWindow._wire_window_state = rebind(_settings__wire_window_state, globals())
PackagePurgerWindow._save_window_state = rebind(_settings__save_window_state, globals())
PackagePurgerWindow._on_remember_window = rebind(_settings__on_remember_window, globals())


PackagePurgerWindow._build_uninstall_group = rebind(_uninstall__build_uninstall_group, globals())
PackagePurgerWindow._on_self_uninstall_clicked = rebind(_uninstall__on_self_uninstall_clicked, globals())
PackagePurgerWindow._on_self_uninstall_confirmed = rebind(_uninstall__on_self_uninstall_confirmed, globals())
PackagePurgerWindow._on_self_uninstall_leftovers_choice = rebind(_uninstall__on_self_uninstall_leftovers_choice, globals())
PackagePurgerWindow._on_self_uninstall_appimage_choice = rebind(_uninstall__on_self_uninstall_appimage_choice, globals())
PackagePurgerWindow._start_self_uninstall = rebind(_uninstall__start_self_uninstall, globals())
PackagePurgerWindow._on_self_uninstall_finished = rebind(_uninstall__on_self_uninstall_finished, globals())
PackagePurgerWindow._quit_after_self_uninstall = rebind(_uninstall__quit_after_self_uninstall, globals())

PackagePurgerWindow._build_update_banner = rebind(_updates__build_update_banner, globals())
PackagePurgerWindow._build_updates_group = rebind(_updates__build_updates_group, globals())
PackagePurgerWindow._format_checked_at = rebind(_updates__format_checked_at, globals())
PackagePurgerWindow._update_plan_for_result = rebind(_updates__update_plan_for_result, globals())
PackagePurgerWindow._update_expected_native_path = rebind(_updates__update_expected_native_path, globals())
PackagePurgerWindow._refresh_updates_ui = rebind(_updates__refresh_updates_ui, globals())
PackagePurgerWindow._on_check_updates_toggled = rebind(_updates__on_check_updates_toggled, globals())
PackagePurgerWindow._on_check_updates_clicked = rebind(_updates__on_check_updates_clicked, globals())
PackagePurgerWindow._start_update_check = rebind(_updates__start_update_check, globals())
PackagePurgerWindow._on_update_check_finished = rebind(_updates__on_update_check_finished, globals())
PackagePurgerWindow._show_update_banner = rebind(_updates__show_update_banner, globals())
PackagePurgerWindow._on_update_banner_view = rebind(_updates__on_update_banner_view, globals())
PackagePurgerWindow._on_update_banner_dismiss = rebind(_updates__on_update_banner_dismiss, globals())
PackagePurgerWindow._schedule_startup_update_check = rebind(_updates__schedule_startup_update_check, globals())
PackagePurgerWindow._on_view_release_clicked = rebind(_updates__on_view_release_clicked, globals())
PackagePurgerWindow._on_download_update_clicked = rebind(_updates__on_download_update_clicked, globals())
PackagePurgerWindow._start_update_download = rebind(_updates__start_update_download, globals())
PackagePurgerWindow._on_update_download_progress = rebind(_updates__on_update_download_progress, globals())
PackagePurgerWindow._on_cancel_update_download = rebind(_updates__on_cancel_update_download, globals())
PackagePurgerWindow._on_update_download_finished = rebind(_updates__on_update_download_finished, globals())
PackagePurgerWindow._copy_to_clipboard = rebind(_updates__copy_to_clipboard, globals())
PackagePurgerWindow._on_copy_update_command_clicked = rebind(_updates__on_copy_update_command_clicked, globals())
PackagePurgerWindow._on_open_update_folder_clicked = rebind(_updates__on_open_update_folder_clicked, globals())
PackagePurgerWindow._on_restart_after_update_clicked = rebind(_updates__on_restart_after_update_clicked, globals())

def _show_unsupported(app):
    # Unsupported distros still get correct app icon (no silent icon loss).
    try:
        app_icons.ensure_user_install()
    except Exception as _exc:
        get_logger(__name__).debug("%s: %s", "_show_unsupported", _exc)
    install_icons()
    install_wm_class()
    Gtk.Window.set_default_icon_name(app_icons.ICON_NAME)
    win = Adw.ApplicationWindow(application=app)
    try:
        win.set_icon_name(app_icons.ICON_NAME)
    except Exception as _exc:
        get_logger(__name__).debug("%s: %s", "_show_unsupported", _exc)
    win.set_title(_("Package Purger"))
    win.set_default_size(560, 360)
    page = Adw.StatusPage(
        icon_name="dialog-warning-symbolic",
        title=_("Unsupported operating system"),
        description=(
            _("Package Purger supports Arch (pacman), Debian/Ubuntu (apt), "
            "Fedora/RHEL (dnf), openSUSE (zypper), and Alpine (apk).")
        ),
    )
    win.set_content(page)
    win.present()


def main(argv=None) -> int:
    install_excepthook()
    setup_logging()
    try:
        i18n.init(app_config.gui_settings().get("language", "auto"))
    except Exception as _exc:
        get_logger(__name__).debug("%s: %s", "i18n.init", _exc)
    try:
        from gi.repository import GLib

        GLib.set_prgname(app_icons.WM_INSTANCE)
    except Exception as _exc:
        get_logger(__name__).debug("%s: %s", "main", _exc)
    # process name `python3` -> `package-purger` (GNOME System Monitor Processes/Resources)
    app_icons.set_process_name(app_icons.WM_INSTANCE)
    if not os_detect.is_supported():
        get_logger("gui").warning("unsupported operating system")
        app = Adw.Application(application_id=app_icons.APP_ID)
        app.connect("activate", _show_unsupported)
        app.run([])
        return 1
    get_logger("gui").info("starting GUI")
    app = PackagePurgerApp()
    return app.run(argv)


if __name__ == "__main__":
    raise SystemExit(main())
