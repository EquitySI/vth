"""Chat service package for interacting with coding agent CLI harnesses."""

from vector_trading.services.chat.harnesses import (
    ChatConfig,
    HarnessConfig,
    HarnessInfo,
    get_chat_dir,
    get_config_path,
    get_db_path,
    get_driver,
    list_harnesses,
    load_config,
    save_config,
    update_harness_config,
)
from vector_trading.services.chat.store import ChatStore, Message, Session

__all__ = [
    "ChatConfig",
    "ChatStore",
    "HarnessConfig",
    "HarnessInfo",
    "Message",
    "Session",
    "get_chat_dir",
    "get_config_path",
    "get_db_path",
    "get_driver",
    "list_harnesses",
    "load_config",
    "save_config",
    "update_harness_config",
]
