"""Input & output video: membaca stream CCTV dan menayangkan video beranotasi ke browser."""
from .live_view import LiveViewServer
from .stream_reader import StreamReader

__all__ = ["LiveViewServer", "StreamReader"]
