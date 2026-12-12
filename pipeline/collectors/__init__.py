from pipeline.collectors.base import Collector
from pipeline.collectors.news import NewsCollector
from pipeline.collectors.satellite import SatelliteCollector
from pipeline.collectors.webcam import WebcamCollector

COLLECTORS: dict[str, type[Collector]] = {
    "satellite": SatelliteCollector,
    "webcam": WebcamCollector,
    "news": NewsCollector,
}

__all__ = ["COLLECTORS", "Collector", "NewsCollector", "SatelliteCollector", "WebcamCollector"]
