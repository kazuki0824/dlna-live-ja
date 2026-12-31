"""Kodi の plugin source 起動点。"""
import sys
import xbmc
import xbmcaddon
import xbmcgui
import xbmcplugin
import xbmcvfs

from kodi_pydtcpip_server.plugin import run

run(sys.argv, xbmc, xbmcgui, xbmcplugin, xbmcaddon.Addon(), xbmcvfs)
