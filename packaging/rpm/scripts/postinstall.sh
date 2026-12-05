#!/bin/sh
set -e
command -v gtk-update-icon-cache >/dev/null 2>&1 && gtk-update-icon-cache -f -t /usr/share/icons/hicolor || :
command -v update-desktop-database >/dev/null 2>&1 && update-desktop-database -q /usr/share/applications || :
command -v kbuildsycoca6 >/dev/null 2>&1 && kbuildsycoca6 || command -v kbuildsycoca5 >/dev/null 2>&1 && kbuildsycoca5 || :
command -v appstreamcli >/dev/null 2>&1 && appstreamcli refresh-cache --force || :
