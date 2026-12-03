def classFactory(iface):
    from .plugin import GeoPublisherPlugin
    return GeoPublisherPlugin(iface)
