"""Kodi の service 起動点。"""
import xbmc
import xbmcaddon
import xbmcvfs

from kodi_pydtcpip_server.service import run

run(xbmc, xbmcaddon.Addon(), xbmcvfs)
