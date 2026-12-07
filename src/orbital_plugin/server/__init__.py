# SPDX-License-Identifier: GPL-3.0-or-later
"""The plugin's local web server: ``127.0.0.1`` only, one token per run,
the built pages and whatever API routes the setup and dashboard packages
register on it. Knows nothing about either of them."""

from orbital_plugin.server.http import HTTPError, LocalServer, Request, Response

__all__ = ["HTTPError", "LocalServer", "Request", "Response"]
