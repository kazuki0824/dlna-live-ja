"""公開用のディレクトリ。再生時の plugin:// 解決には依存しない。"""
from .catalog import CatalogError
from .config import Config, ConfigError
from .selection import SelectionError
from .service import catalog_entries


def run(argv, xbmc, xbmcgui, xbmcplugin, addon, xbmcvfs) -> None:
    handle = int(argv[1])
    success = False
    try:
        if addon.getSetting("enabled") != "true":
            raise ConfigError("録画提供サービスは無効です。")
        config = Config.from_addon(addon, xbmcvfs.translatePath)
        items = []
        for entry in catalog_entries(config, argv[0]):
            li = xbmcgui.ListItem(label=entry.label, path=entry.uri, offscreen=True)
            if not entry.folder:
                li.setProperty("IsPlayable", "true")
                li.setMimeType("application/vnd.apple.mpegurl" if entry.uri.endswith(".m3u8") else "video/mp2t")
                li.setContentLookup(False)
                # VideoInfoTag に他の URL を持たせない。UPnP BuildObject がパスを上書きし得るため。
                tag = li.getVideoInfoTag()
                tag.setTitle(entry.label)
                tag.setMediaType("movie")
                if entry.duration is not None:
                    tag.setDuration(entry.duration)
            items.append((entry.uri, li, entry.folder))
        if items and not xbmcplugin.addDirectoryItems(handle, items, len(items)):
            raise CatalogError("Kodi が公開用一覧を受理しませんでした。")
        xbmcplugin.setContent(handle, "videos")
        success = True
    except (ConfigError, CatalogError, SelectionError):
        xbmc.log("[plugin.video.pydtcpip] catalog unavailable; check configuration", xbmc.LOGWARNING)
    except Exception:
        xbmc.log("[plugin.video.pydtcpip] unexpected catalog failure", xbmc.LOGERROR)
    finally:
        xbmcplugin.endOfDirectory(handle, succeeded=success, cacheToDisc=False)
