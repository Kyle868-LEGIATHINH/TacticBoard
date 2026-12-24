"""Terminal user interface built with Textual."""

__all__ = ["NeonChessApp"]


def __getattr__(name: str):
    if name == "NeonChessApp":
        from .app import NeonChessApp
        return NeonChessApp
    raise AttributeError(name)
